"""Online Pipeline: 질문 처리 → 검색 단계들 → 후처리 → 문맥 → 프롬프트 → LLM → 검증.

단계 순서는 고정이고, 각 단계의 기법은 설정의 연산자(app/operators)로 고른다.
실행기가 연산자 호출마다 Trace 단계를 열고(입력·출력·설정·앞 단계 기록), 연산자의 캐시 정책에 따라 결과를 재사용한다.
검색 단계가 여러 개면(예: coarse → fine) 뒤 단계는 앞 단계 결과(또는 그 부모·자식) 안에서만 찾는다.

캐시(cfg.cache): 질문 임베딩·검색(벡터/BM25/RRF 각각)·재정렬·LLM 생성 결과를 단계별로 재사용한다.
적중 여부·키·아낀 시간은 stage_traces 와 실행 결과의 "cache" 에 남는다.
"""
from __future__ import annotations

import time
from typing import Any, Callable

import numpy as np

from app import operators
from app.config import PipelineConfig, RetrievalStage, Step
from app.core.generation.providers import openai_cache_scope
from app.core.validation.citations import render_sources
from app.observability.tracer import Tracer, new_id
from app.operators.embed_ops import embed_key
from app.pipeline.index_store import LoadedIndex, ensure_vector_index, load_index
from app.schemas.models import Chunk, GenerationResult, SearchQuery, SearchResult, ValidationReport, utcnow
from app.storage import cache, db, vector_store
from app.storage.artifacts import write_json


# ---------------------------------------------------------------------------
# 단계 캐시
# ---------------------------------------------------------------------------
def cached_stage(st: Any, cfg: PipelineConfig, stage: str, key_parts: tuple, compute: Any,
                 cost_of: Any = None) -> tuple[Any, bool]:
    """캐시 정책(cfg.cache)에 따라 compute() 결과를 재사용하거나 계산해 저장한다. 반환: (값, 적중 여부)."""
    mode = cfg.cache.mode_for(stage)
    if mode == "bypass":
        st.mark_cache(None, None)
        return compute(), False
    key = cache.make_key(stage, *key_parts)
    if cache.readable(mode):
        entry = cache.get(stage, key)
        if entry is not None:
            st.mark_cache(True, key, entry.compute_ms, entry.cost_usd)
            return entry.value, True
    t0 = time.perf_counter()
    value = compute()
    if cache.writable(mode):
        cache.put(stage, key, value, compute_ms=(time.perf_counter() - t0) * 1000,
                  cost_usd=cost_of(value) if cost_of else None)
    st.mark_cache(False, key)
    return value, False


def to_result(c: Chunk, score: float, rank: int, method: str, details: dict | None = None, *,
              index: str | None = None, vector_row: int | None = None,
              expanded_from: list[str] | None = None) -> SearchResult:
    return SearchResult(chunk_id=c.chunk_id, document_id=c.document_id, source_file=c.source_file,
                        pdf_page=c.pdf_pages[0], pdf_pages=c.pdf_pages, printed_pages=c.printed_pages,
                        section_title=c.section_title, applicable_models=c.applicable_models,
                        model_scope_basis=c.model_scope_basis, text=c.text, score=score, rank=rank,
                        retrieval_method=method, details=details or {},
                        vector_row=vector_row if vector_row is not None else c.vector_row,
                        char_start=c.char_start, char_end=c.char_end, section_path=c.section_path,
                        level=c.level, index=index, parent_id=c.parent_id, expanded_from=expanded_from or [])


# ---------------------------------------------------------------------------
# 연산자 실행 맥락
# ---------------------------------------------------------------------------
class QueryContext:
    """연산자에게 주는 실행 맥락: 인덱스·질문·범위·필터, 질문 임베딩·벡터 검색 도우미, Trace 메모."""

    def __init__(self, cfg: PipelineConfig, idx: LoadedIndex, tracer: Tracer, question: str,
                 openai_api_key: str | None = None):
        self.cfg, self.idx, self.tracer = cfg, idx, tracer
        self.question = question
        self.mode = cfg.mode
        self.openai_api_key = openai_api_key
        self.query = SearchQuery(raw_question=question, normalized=question)
        self.top_k = 10
        self.allowed: set[str] | None = None
        self.model_filter: list[str] = []
        self.weights: dict[str, float] = {}
        self.note: dict[str, Any] = {}
        self.handle: Any = None
        self._qv: dict[str, np.ndarray] = {}
        self.query_vectors: dict[str, np.ndarray] = {}

    # --- 검색 도우미 ------------------------------------------------------
    def query_vector(self, index: str) -> np.ndarray:
        """질문 임베딩 (인덱스의 임베딩 연산자로). 같은 임베딩 설정이면 한 번만 계산·기록한다."""
        step = self.idx.indexes[index].embedder
        if step is None:
            raise ValueError(f"인덱스 '{index}' 에는 임베딩이 없습니다")
        if index in self.query_vectors:
            return self.query_vectors[index]
        text = self.query.normalized
        setting = self.cfg.query_embedding
        if setting is not None:
            text = f"{setting.prefix}{text}{setting.suffix}"
            if not setting.use_model_prefix and "query_prefix" in step.params:
                step = step.model_copy(update={"params": {**step.params, "query_prefix": ""}})
        ek = embed_key(step.op, step.params)
        if step.op == "openai":
            ek = {**ek, "provider_scope": openai_cache_scope(self.openai_api_key)}
        k = str(sorted(ek.items()))
        if self.handle is not None and "query_embedding" not in (self.handle.after or []):
            self.handle.after = [*(self.handle.after or []), "query_embedding"]
        if k in self._qv:
            return self._qv[k]
        with self.tracer.stage("query_embedding", input={"text": text, "index": index},
                               config=step, after=["query_processing"], operator=f"embed.{step.op}") as st:
            def compute() -> np.ndarray:
                op = operators.get("embed", step.op)
                return op.fn(op.parse(step.params), self).embed_query(text)

            qv, hit = cached_stage(st, self.cfg, "query_embedding", ("query", text, ek), compute)
            qv = np.asarray(qv)
            st.summary = {"model": step.params.get("model", step.op), "dim": int(qv.shape[0]),
                          "norm": round(float((qv ** 2).sum() ** 0.5), 4),
                          "head": [round(float(x), 4) for x in qv[:8]], "cache_hit": hit}
        self._qv[k] = qv
        return qv

    def vector_search(self, index: str, qv: np.ndarray, k: int, exact: bool) -> tuple[list[dict], dict]:
        iv = self.idx.index_version
        args = dict(model_filter=self.model_filter or None, exact=exact, index=None if self.idx.legacy else index,
                    chunk_ids=sorted(self.allowed) if self.allowed is not None else None)
        try:
            return vector_store.search(iv, qv, k, **args)
        except vector_store.MissingCollection:
            ensure_vector_index(iv)
            return vector_store.search(iv, qv, k, **args)

    def allowed_positions(self, index: str) -> set[int] | None:
        """BM25 등 위치 기반 검색기용: 범위·모델 필터를 통과한 인덱스 안의 위치."""
        if self.allowed is None and not self.model_filter:
            return None
        want = set(self.model_filter)
        out = set()
        for i, cid in enumerate(self.idx.index_unit_ids(index)):
            if self.allowed is not None and cid not in self.allowed:
                continue
            if want and not (set(self.idx.by_id[cid].applicable_models) & want):
                continue
            out.add(i)
        return out

    def result(self, chunk_id: str, score: float, rank: int, method: str, details: dict | None = None, **kw) -> SearchResult:
        return to_result(self.idx.by_id[chunk_id], score, rank, method, details, **kw)

    def hit_text(self, hit: SearchResult) -> str:
        """결과를 비교·재정렬할 때 쓸 텍스트: 색인한 텍스트(있으면), 아니면 섹션 경로 + 본문."""
        text = self.idx.index_text(hit.index, hit.chunk_id)
        if text is not None:
            return text
        return (" > ".join(hit.section_path) + "\n" + hit.text) if hit.section_path else hit.text


def _unwrap(stored: Any) -> tuple[Any, dict]:
    if isinstance(stored, dict) and set(stored) == {"v", "note"}:
        return stored["v"], stored["note"]
    return stored, {}  # 예전 형식 캐시 (LLM 응답)


def call_op(ctx: QueryContext, slot: str, step: Step, args: tuple, *, name: str, after: list[str] | None,
            input_view: Any, key_input: Any, encode: Callable[[Any], Any] = lambda v: v,
            decode: Callable[[Any], Any] = lambda v: v,
            output_view: Callable[[Any, dict], Any] = lambda v, note: v,
            summary: Callable[[Any], dict] = lambda v: {}) -> Any:
    """연산자 하나 실행: Trace 단계 열기 → (캐시 확인) → 실행 → 입력·출력 기록."""
    op = operators.get(slot, step.op)
    p = op.parse(step.params)
    with ctx.tracer.stage(name, input=input_view, config=step, after=after, operator=f"{slot}.{step.op}") as st:
        ctx.note, ctx.handle = {}, st

        def compute() -> dict:
            value = encode(op.fn(*args, p, ctx))
            return {"v": value, "note": dict(ctx.note)}

        if op.cache:
            parts = op.cache_key(*args, p) if op.cache_key else (slot, step.op, step.params, key_input)
            if slot == "generate" and step.op == "openai":
                parts = (*parts, openai_cache_scope(ctx.openai_api_key))
            stored, hit = cached_stage(st, ctx.cfg, op.cache, parts, compute,
                                       cost_of=(lambda v: _unwrap(v)[0].get("cost_usd")) if slot == "generate" else None)
        else:
            stored, hit = compute(), False
        raw, note = _unwrap(stored)
        ctx.note, ctx.last_hit = note, hit
        value = decode(raw)
        st.output = output_view(value, note)
        st.summary = {**summary(value), **({"cache_hit": hit} if op.cache else {})}
        ctx.handle = None
    return value


def _hits_in(v: list[SearchResult]) -> list[dict]:
    return [h.model_dump() for h in v]


def _hits_out(v: list[dict]) -> list[SearchResult]:
    return [SearchResult.model_validate(h) for h in v]


def _fingerprint(hits: list[SearchResult]) -> list:
    return [[h.chunk_id, round(h.score, 6)] for h in hits]


# ---------------------------------------------------------------------------
# 단계별 실행
# ---------------------------------------------------------------------------
def process_query(ctx: QueryContext) -> SearchQuery:
    steps = []
    with ctx.tracer.stage("query_processing", input={"question": ctx.question},
                          config={"steps": [s.model_dump() for s in ctx.cfg.query]}, after=[]) as st:
        q = SearchQuery(raw_question=ctx.question, normalized=ctx.question)
        for step in ctx.cfg.query:
            op = operators.get("query", step.op)
            before = q.normalized
            ctx.query = q
            q = op.fn(q, op.parse(step.params), ctx)
            steps.append({"op": step.op, "label": op.label, "before": before, "after": q.normalized,
                          "detected_models": q.detected_models})
        q = q.model_copy(update={"top_k": ctx.cfg.retrieval[-1].top_k})
        st.output = {**q.model_dump(), "steps": steps}
    ctx.query = q
    return q


def _retriever_names(stage: RetrievalStage, prefix: str) -> list[str]:
    counts: dict[str, int] = {}
    for r in stage.retrievers:
        counts[r.op] = counts.get(r.op, 0) + 1
    out = []
    for r in stage.retrievers:
        base = operators.get("retrieve", r.op).trace_name or r.op
        out.append(prefix + (f"{base}:{r.params['index']}" if counts[r.op] > 1 else base))
    return out


def _labels(stage: RetrievalStage) -> list[str]:
    ops = [r.op for r in stage.retrievers]
    return [r.op if ops.count(r.op) == 1 else f"{r.op}:{r.params['index']}" for r in stage.retrievers]


def run_retriever(ctx: QueryContext, step: Step, name: str, after: list[str],
                  scope_note: dict | None = None) -> list[SearchResult]:
    key_input = {"q": ctx.query.normalized, "iv": ctx.idx.index_version, "k": ctx.top_k, "filter": ctx.model_filter,
                 "scope": sorted(ctx.allowed) if ctx.allowed is not None else None}
    if step.op == "dense":
        vector = ctx.query_vectors.get(step.params["index"])
        if vector is not None:
            key_input["query_vector"] = vector.tolist()
        elif ctx.cfg.query_embedding is not None:
            key_input["query_embedding"] = ctx.cfg.query_embedding.model_dump()
        embedder = ctx.idx.indexes[step.params["index"]].embedder
        if vector is None and embedder is not None and embedder.op == "openai":
            key_input["provider_scope"] = openai_cache_scope(ctx.openai_api_key)
    return call_op(
        ctx, "retrieve", step, (ctx.query,), name=name, after=after,
        input_view={"query": ctx.query.normalized, "top_k": step.params.get("top_k") or ctx.top_k,
                    "filter": ctx.model_filter, "scope": scope_note, "index": step.params.get("index")},
        key_input=key_input, encode=_hits_in, decode=_hits_out,
        output_view=lambda v, note: {**note, "results": _brief(v)},
        summary=lambda v: {"n": len(v), "top_score": v[0].score if v else None})


def run_fusion(ctx: QueryContext, step: Step, lists: dict[str, list[SearchResult]], name: str,
               after: list[str]) -> list[SearchResult]:
    return call_op(
        ctx, "fuse", step, (lists,), name=name, after=after,
        input_view={k: [h.chunk_id for h in v] for k, v in lists.items()},
        key_input={"lists": {k: _fingerprint(v) for k, v in lists.items()}, "k": ctx.top_k, "weights": ctx.weights},
        encode=_hits_in, decode=_hits_out,
        output_view=lambda v, note: {**note, "results": _brief(v)},
        summary=lambda v: {"n": len(v), "both": sum(sum(bool(rank) for rank in h.details.get("ranks", {}).values()) > 1 for h in v)})


def run_retrieval(ctx: QueryContext) -> tuple[list[SearchResult], dict[str, list[SearchResult]], str]:
    """검색 단계들을 차례로. 반환: (마지막 단계 결과, 단계·검색기별 결과, 마지막 Trace 단계 이름)."""
    cfg, q = ctx.cfg, ctx.query
    many = len(cfg.retrieval) > 1
    by_stage: dict[str, list[SearchResult]] = {}
    last_node: dict[str, str] = {}
    extra: dict[str, list[SearchResult]] = {}
    results: list[SearchResult] = []
    for stage in cfg.retrieval:
        prefix = f"{stage.name}/" if many else ""
        level = cfg.stage_level(stage)
        ctx.top_k = stage.top_k
        ctx.model_filter = q.model_filter if stage.use_model_filter else []
        ctx.allowed = None
        after = ["query_processing"]
        scope_note = None
        if stage.scope:
            ctx.allowed = ctx.idx.scope_ids([h.chunk_id for h in by_stage[stage.scope]], level)
            after.append(last_node[stage.scope])
            scope_note = {"from": stage.scope, "level": level, "n_allowed": len(ctx.allowed)}
        names = _retriever_names(stage, prefix)
        labels = _labels(stage)
        lists: dict[str, list[SearchResult]] = {}
        for r, name, label in zip(stage.retrievers, names, labels):
            ctx.weights[label] = r.params.get("weight", 1.0)
            lists[label] = run_retriever(ctx, r, name, list(after), scope_note)
            extra[f"{prefix}{label}"] = lists[label]
        if stage.fuse is not None:
            fname = prefix + (operators.get("fuse", stage.fuse.op).trace_name or stage.fuse.op)
            ctx.weights = {lab: r.params.get("weight", 1.0) for lab, r in zip(labels, stage.retrievers)}
            results = run_fusion(ctx, stage.fuse, lists, fname, names)
            last_node[stage.name] = fname
        else:
            results = lists[labels[0]][:stage.top_k]
            last_node[stage.name] = names[0]
        by_stage[stage.name] = results
        if many:
            extra[stage.name] = results
    extra["first_stage"] = results
    return results, extra, last_node[cfg.retrieval[-1].name]


def run_post(ctx: QueryContext, hits: list[SearchResult], after: str) -> tuple[list[SearchResult], str]:
    seen: dict[str, int] = {}
    for step in ctx.cfg.post:
        op = operators.get("post", step.op)
        base = op.trace_name or step.op
        seen[base] = seen.get(base, 0) + 1
        name = base if seen[base] == 1 else f"{base}#{seen[base]}"
        before = hits
        hits = call_op(
            ctx, "post", step, (hits,), name=name, after=[after],
            input_view={"query": ctx.query.normalized, "candidates": [h.chunk_id for h in before]},
            key_input={"q": ctx.query.normalized, "iv": ctx.idx.index_version, "hits": _fingerprint(before)},
            encode=_hits_in, decode=_hits_out,
            output_view=lambda v, note: {**note, "results": _brief(v)},
            summary=lambda v, before=before: {"n_in": len(before), "n": len(v),
                                              "moved": sum(1 for h in v if h.details.get("rank_change")),
                                              "expanded": sum(1 for h in v if h.expanded_from)})
        after = name
    return hits, after


SNIPPET_CHARS = 300


def _brief(results: list[SearchResult]) -> list[dict]:
    """Trace 기록용 결과 요약: 순위·점수와 함께 '어디의 무슨 내용인지'(출처·본문 앞부분)를 남긴다."""
    return [{"rank": r.rank, "chunk_id": r.chunk_id, "score": round(r.score, 5), "method": r.retrieval_method,
             "source_file": r.source_file, "pdf_pages": r.pdf_pages, "section": r.section_title,
             "models": r.applicable_models, "vector_row": r.vector_row, "level": r.level, "index": r.index,
             "parent_id": r.parent_id, "expanded_from": r.expanded_from, "details": r.details,
             "text": r.text[:SNIPPET_CHARS] + ("…" if len(r.text) > SNIPPET_CHARS else "")} for r in results]


# ---------------------------------------------------------------------------
# Full RAG run
# ---------------------------------------------------------------------------
def retrieve(question: str, cfg: PipelineConfig, idx: LoadedIndex, tracer: Tracer, *,
             openai_api_key: str | None = None) -> tuple[list[SearchResult], dict[str, Any], QueryContext]:
    """질문 처리 + 검색 단계 + 후처리 (Retrieval Lab 에서도 사용)."""
    ctx = QueryContext(cfg, idx, tracer, question, openai_api_key)
    process_query(ctx)
    results, extra, last = run_retrieval(ctx)
    results, last = run_post(ctx, results, last)
    ctx.last_node = last
    return results, extra, ctx


def run_query(question: str, cfg: PipelineConfig, index_version: str, created_by: str = "unknown",
              experiment_id: str | None = None, question_id: str | None = None, generate: bool = True,
              gold_pages: list[tuple[str, int]] | None = None, *, openai_api_key: str | None = None,
              include_context: bool = False, experiment_attempt: str | None = None) -> dict[str, Any]:
    """질문 1개 실행. 반환 dict는 SQLite 산출물에도 저장된다."""
    run_id = new_id("run")
    conn = db.get_conn()
    index = conn.execute("SELECT work_id FROM index_versions WHERE index_version=?", (index_version,)).fetchone()
    tracer = Tracer(stage_type="online", run_id=run_id, work_id=index["work_id"] if index else None)
    conn.execute("INSERT INTO runs (run_id, experiment_id, experiment_attempt, trace_id, question_id, question, "
                 "created_at, created_by, pipeline_config_hash, index_version, status) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (run_id, experiment_id, experiment_attempt, tracer.trace_id, question_id, question, utcnow().isoformat(), created_by,
                  cfg.config_hash(), index_version, "running"))
    t0 = time.perf_counter()
    out: dict[str, Any] = {"run_id": run_id, "trace_id": tracer.trace_id, "question": question,
                           "index_version": index_version, "config": cfg.model_dump(), "config_hash": cfg.config_hash()}
    try:
        with tracer.stage("rag_pipeline", input={"question": question}, config={"config_hash": cfg.config_hash()}):
            idx = load_index(index_version)
            mode = cfg.mode
            results: list = []
            last = "query_processing"
            if mode == "rag" or not generate:
                results, extra, ctx = retrieve(question, cfg, idx, tracer, openai_api_key=openai_api_key)
                last = ctx.last_node
                out["retrieval"] = [r.model_dump() for r in results]
                out["retrieval_stages"] = {k: [r.model_dump() for r in v] for k, v in extra.items()}
            else:
                ctx = QueryContext(cfg, idx, tracer, question, openai_api_key)
                process_query(ctx)
            q = ctx.query
            out["query"] = q.model_dump()
            if mode == "gold_context" and gold_pages:
                gp = set(gold_pages)
                results = [to_result(c, 1.0, i, "gold", {}) for i, c in enumerate(
                    [c for c in idx.chunks if any((c.source_file, p) in gp for p in c.pdf_pages)], start=1)]
                out["retrieval"] = [r.model_dump() for r in results]

            records = []
            if (generate or include_context) and mode != "llm_only":
                records, excluded = call_op(
                    ctx, "context", cfg.context, (results,), name="context_assembly", after=[last],
                    input_view={"n_results": len(results), "results": [r.chunk_id for r in results]}, key_input=None,
                    # 프롬프트에 쓸 청크 전문과 출처를 Trace에 남긴다.
                    output_view=lambda v, note: {"included": [c.model_dump() for c in v[0]],
                                                 "excluded": [e.model_dump() for e in v[1]]},
                    summary=lambda v: {"included": len(v[0]), "excluded": len(v[1]),
                                       "tokens": sum(c.token_count for c in v[0])})
                out["context"] = [c.model_dump() for c in records]
                out["excluded"] = [e.model_dump() for e in excluded]
            if generate:
                messages, labels = call_op(
                    ctx, "prompt", cfg.prompt, (question, records), name="prompt_construction",
                    after=["context_assembly" if mode != "llm_only" else "query_processing"],
                    input_view=None, key_input=None,
                    output_view=lambda v, note: {"messages": v[0], "labels": v[1]})
                g = cfg.generation

                def readable(resp: dict, note: dict) -> dict:
                    # 화면이 읽기 좋은 모양: 답변·사용량·비용·요청 본문 (메시지는 입력에 있으므로 빼고 모델·파라미터만)
                    hit = ctx.last_hit
                    return {"answer": resp["text"], "usage": {"input": resp["input_tokens"], "output": resp["output_tokens"]},
                            "cost_usd": 0.0 if hit and resp["cost_usd"] is not None else resp["cost_usd"],
                            "latency_ms": 0.0 if hit else round(resp["latency_ms"], 1), "cached": hit,
                            "notes": _gen_notes(resp, hit),
                            "request": {k: v for k, v in (resp["request"] or {}).items() if k != "messages"}}

                resp = call_op(
                    ctx, "generate", g, (messages,), name="llm_generation", after=["prompt_construction"],
                    input_view={"messages": messages, "n_messages": len(messages)}, key_input=None,
                    output_view=readable,
                    summary=lambda v: {"input_tokens": v["input_tokens"], "output_tokens": v["output_tokens"],
                                       "latency_ms": 0.0 if ctx.last_hit else round(v["latency_ms"], 1),
                                       "cost_usd": 0.0 if ctx.last_hit and v["cost_usd"] is not None else v["cost_usd"]})
                cached = ctx.last_hit
                gen = GenerationResult(provider=g.op, model=g.params.get("model") or "mock",
                                       prompt_version=str(cfg.prompt.params.get("version", cfg.prompt.op)),
                                       mode=mode, messages=messages, answer=resp["text"],
                                       input_tokens=resp["input_tokens"], output_tokens=resp["output_tokens"],
                                       latency_ms=0.0 if cached else resp["latency_ms"],
                                       cost_usd=0.0 if cached and resp["cost_usd"] is not None else resp["cost_usd"],
                                       raw_response=resp["raw"], cached=cached)
                answer = resp["text"]
                report = _validate(ctx, answer, labels, records)
                gen.cited_chunk_ids = [c.chunk_id for c in report.citations if c.exists_in_context]
                out["generation"] = gen.model_dump(exclude={"raw_response", "messages"})
                out["messages"] = messages
                out["labels"] = labels
                out["validation"] = report.model_dump()
                sources = render_sources(report)
                out["final_answer"] = answer + (f"\n\n**출처**\n{sources}" if sources else "")
        status, err = "ok", None
    except Exception as e:
        status, err = "error", f"{type(e).__name__}: {e}"
        out["error"] = err
    out["total_ms"] = (time.perf_counter() - t0) * 1000
    out["stage_timings_ms"] = {k: round(v, 1) for k, v in tracer.timings.items()}
    out["cache"] = tracer.cache
    out["cache_policy"] = cfg.cache.model_dump()
    path = f"runs/{run_id}.json"
    summary = {"validation": out.get("validation", {}).get("status"),
               "n_results": len(out.get("retrieval", [])),
               "tokens": [out.get("generation", {}).get("input_tokens"), out.get("generation", {}).get("output_tokens")],
               "cache_hits": sum(1 for c in tracer.cache.values() if c["hit"]),
               "cache_saved_ms": round(sum(c["saved_ms"] or 0 for c in tracer.cache.values() if c["hit"]), 1)}
    with db.transaction() as conn:
        write_json(path, out)
        conn.execute("UPDATE runs SET status=?, total_ms=?, result_path=?, summary=?, error=? WHERE run_id=?",
                     (status, out["total_ms"], path, db.dumps(summary), err, run_id))
    return out


def _gen_notes(resp: dict, cached: bool) -> list[str]:
    return list(resp.get("notes") or []) + ([f"캐시된 응답 (처음 생성 {resp['latency_ms']:.0f} ms)"] if cached else [])


def _validate(ctx: QueryContext, answer: str, labels: dict, records: list) -> ValidationReport:
    reports: list[ValidationReport] = []
    prev = "llm_generation"
    for i, step in enumerate(ctx.cfg.validation):
        op = operators.get("validate", step.op)
        name = "citation_validation" if step.op == "citations" and i == 0 else (op.trace_name or step.op)
        with ctx.tracer.stage(name, input={"answer": answer, "labels": labels}, config=step, after=[prev],
                              operator=f"validate.{step.op}") as st:
            report = op.fn(answer, labels, records, op.parse(step.params), ctx)
            st.output = report.model_dump()
            st.summary = {"status": report.status}
        reports.append(report)
        prev = name
    if not reports:
        return ValidationReport(status="no_citation", notes=["검증 단계 없음 (인용 검증을 하지 않음)"])
    main = reports[0]
    for r in reports[1:]:
        main.notes.extend(r.notes)
        if r.status != "valid" and main.status == "valid":
            main.status = r.status
    return main
