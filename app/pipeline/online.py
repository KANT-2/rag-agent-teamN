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
from app.cancellation import checkpoint
from app.config import PipelineConfig, RetrievalStage, Step, get_settings
from app.core.validation.citations import answer_with_sources
from app.observability.tracer import StageHandle, Tracer, new_id
from app.operators.embed_ops import embed_key
from app.pipeline.index_store import LoadedIndex, ensure_vector_index, load_index
from app.pipeline.resolve import config_for_index
from app.schemas.models import (
    Chunk,
    GenerationResult,
    SearchQuery,
    SearchResult,
    ValidationReport,
    utcnow,
)
from app.storage import cache, db, vector_store
from app.storage.artifacts import write_json

DEFAULT_TOP_K = 10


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
    """질문 처리·검색·후처리·답변 연산자가 ctx 로 받는 것.

    실행기가 채우는 값
      cfg, idx, tracer, question, openai_api_key
      query         처리한 질문 (질문 처리 단계 뒤)
      top_k         지금 검색 단계의 Top-K
      allowed       지금 검색 단계의 범위 (앞 단계 결과로 좁힌 청크 ID) 또는 None
      model_filter  지금 검색 단계의 모델명 필터
      weights       지금 융합 단계의 검색기별 가중치 {검색기 라벨: 가중치}
    연산자가 쓰는 도우미
      note          Trace 출력에 덧붙일 메모 (연산자 호출마다 비워진다)
      query_vector(index), vector_search(...), allowed_positions(index), result(...), hit_text(hit)
    """

    def __init__(self, cfg: PipelineConfig, idx: LoadedIndex, tracer: Tracer, question: str,
                 openai_api_key: str | None = None):
        self.cfg, self.idx, self.tracer = cfg, idx, tracer
        self.question = question
        self.openai_api_key = openai_api_key
        self.query = SearchQuery(raw_question=question, normalized=question)
        self.top_k = DEFAULT_TOP_K
        self.allowed: set[str] | None = None
        self.model_filter: list[str] = []
        self.weights: dict[str, float] = {}
        self.note: dict[str, Any] = {}
        self.stage: StageHandle | None = None   # 지금 실행 중인 연산자의 Trace 단계
        self.last_cache_hit = False             # 마지막 call_op 결과가 캐시에서 왔는지
        self._query_vectors: dict[str, np.ndarray] = {}  # query_embedding_key → 벡터

    @property
    def mode(self) -> str:
        return self.cfg.mode

    # --- 질문 임베딩 ------------------------------------------------------
    def query_embedding_input(self, index: str) -> tuple[Step, str]:
        """(질문 임베딩에 쓸 임베딩 설정, 넣을 텍스트). 인덱스의 임베딩 연산자 + 질문 임베딩 설정."""
        step = self.idx.indexes[index].embedder
        if step is None:
            raise ValueError(f"인덱스 '{index}' 에는 임베딩이 없습니다")
        text = self.query.normalized
        setting = self.cfg.query_embedding
        if setting is not None:
            text = f"{setting.prefix}{text}{setting.suffix}"
            if not setting.use_model_prefix and "query_prefix" in step.params:
                step = step.model_copy(update={"params": {**step.params, "query_prefix": ""}})
        return step, text

    def query_embedding_key(self, index: str) -> str:
        """같은 질문 벡터인지 가리는 키 (임베딩 설정·질문 텍스트·OpenAI 범위)."""
        step, text = self.query_embedding_input(index)
        ek = embed_key(step.op, step.params)
        if step.op == "openai":
            ek = {**ek, "provider_scope": get_settings().openai_cache_scope(self.openai_api_key)}
        return cache.make_key("query", text, ek)

    def set_query_vector(self, index: str, vector: np.ndarray) -> None:
        """이미 계산해 둔 질문 벡터를 쓰게 한다 (단계별 작업에서 앞 단계 결과를 이어 쓸 때)."""
        self._query_vectors[self.query_embedding_key(index)] = vector

    def query_vector(self, index: str) -> np.ndarray:
        """질문 임베딩 (인덱스의 임베딩 연산자로). 같은 임베딩 설정이면 한 번만 계산·기록한다."""
        key = self.query_embedding_key(index)
        if self.stage is not None and "query_embedding" not in (self.stage.after or []):
            self.stage.after = [*(self.stage.after or []), "query_embedding"]
        if key in self._query_vectors:
            return self._query_vectors[key]
        step, text = self.query_embedding_input(index)
        with self.tracer.stage("query_embedding", input={"text": text, "index": index},
                               config=step, after=["query_processing"], operator=f"embed.{step.op}") as st:
            def compute() -> np.ndarray:
                op = operators.get("embed", step.op)
                return op.fn(op.parse(step.params), self).embed_query(text)

            found = cache.cached("query_embedding", self.cfg.cache.mode_for("query_embedding"), (key,), compute)
            st.mark_cache(found.hit, found.key, found.saved_ms)
            qv = np.asarray(found.value)
            st.summary = {"model": step.params.get("model", step.op), "dim": int(qv.shape[0]),
                          "norm": round(float((qv ** 2).sum() ** 0.5), 4),
                          "head": [round(float(x), 4) for x in qv[:8]], "cache_hit": bool(found.hit)}
        self._query_vectors[key] = qv
        return qv

    # --- 검색 도우미 ------------------------------------------------------
    def vector_search(self, index: str, qv: np.ndarray, k: int, exact: bool) -> tuple[list[dict], dict]:
        iv = self.idx.index_version
        args = dict(model_filter=self.model_filter or None, exact=exact, index=index,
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


def _has_answer(entry: dict) -> bool:
    text = entry["v"].get("text")
    return isinstance(text, str) and bool(text.strip())


def call_op(ctx: QueryContext, slot: str, step: Step, args: tuple, *, name: str, after: list[str] | None,
            input_view: Any, key_input: Any, encode: Callable[[Any], Any] = lambda v: v,
            decode: Callable[[Any], Any] = lambda v: v,
            output_view: Callable[[Any, dict], Any] = lambda v, note: v,
            summary: Callable[[Any], dict] = lambda v: {}) -> Any:
    """연산자 하나 실행: Trace 단계 열기 → (캐시 확인) → 실행 → 입력·출력 기록.
    캐시에는 결과와 함께 연산자가 남긴 메모(ctx.note)를 저장해, 적중해도 Trace 가 같게 보인다."""
    checkpoint()
    op = operators.get(slot, step.op)
    p = op.parse(step.params)
    with ctx.tracer.stage(name, input=input_view, config=step, after=after, operator=f"{slot}.{step.op}") as st:
        ctx.note, ctx.stage = {}, st

        def compute() -> dict:
            value = encode(op.fn(*args, p, ctx))
            return {"v": value, "note": dict(ctx.note)}

        if op.cache:
            parts = op.cache_key(*args, p, ctx) if op.cache_key else (slot, step.op, step.params, key_input)
            found = cache.cached(op.cache, ctx.cfg.cache.mode_for(op.cache), parts, compute,
                                 cost_of=lambda v: v["v"].get("cost_usd") if isinstance(v["v"], dict) else None,
                                 accept=_has_answer if slot == "generate" else None)
            st.mark_cache(found.hit, found.key, found.saved_ms, found.saved_cost)
            stored, hit = found.value, bool(found.hit)
        else:
            stored, hit = compute(), False
        ctx.note, ctx.last_cache_hit = stored["note"], hit
        value = decode(stored["v"])
        st.output = output_view(value, ctx.note)
        st.summary = {**summary(value), **({"cache_hit": hit} if op.cache else {})}
        ctx.stage = None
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


def retriever_labels(stage: RetrievalStage) -> list[tuple[str, str]]:
    """검색기마다 (라벨, Trace 단계 이름). 같은 연산자가 둘 이상이면 ':인덱스' 를 붙여 구분한다.
    라벨은 융합 입력·가중치의 키, 단계 이름은 연산자의 trace_name 기준."""
    ops = [r.op for r in stage.retrievers]
    out = []
    for r in stage.retrievers:
        suffix = f":{r.params['index']}" if ops.count(r.op) > 1 else ""
        out.append((r.op + suffix, (operators.get("retrieve", r.op).trace_name or r.op) + suffix))
    return out


def run_retriever(ctx: QueryContext, step: Step, name: str, after: list[str],
                  scope_note: dict | None = None) -> list[SearchResult]:
    key_input = {"q": ctx.query.normalized, "iv": ctx.idx.index_version, "k": ctx.top_k, "filter": ctx.model_filter,
                 "scope": sorted(ctx.allowed) if ctx.allowed is not None else None}
    if operators.get("retrieve", step.op).needs_embedding:
        key_input["query_embedding"] = ctx.query_embedding_key(step.params["index"])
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
    """검색 단계들을 차례로. 반환: (마지막 단계 결과, 단계·검색기별 결과, 마지막 Trace 단계 이름).
    뒤 단계에 scope 가 있으면 그 앞 단계 결과(또는 그 부모·자식) 안에서만 찾는다."""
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
        labels = retriever_labels(stage)
        names = [prefix + name for _, name in labels]
        lists: dict[str, list[SearchResult]] = {}
        for r, (label, _), name in zip(stage.retrievers, labels, names):
            lists[label] = run_retriever(ctx, r, name, list(after), scope_note)
            extra[f"{prefix}{label}"] = lists[label]
        if stage.fuse is not None:
            fname = prefix + (operators.get("fuse", stage.fuse.op).trace_name or stage.fuse.op)
            ctx.weights = {label: r.params.get("weight", 1.0) for (label, _), r in zip(labels, stage.retrievers)}
            results = run_fusion(ctx, stage.fuse, lists, fname, names)
            last_node[stage.name] = fname
        else:
            results = lists[labels[0][0]][:stage.top_k]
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
             openai_api_key: str | None = None) -> tuple[list[SearchResult], dict[str, Any], QueryContext, str]:
    """질문 처리 + 검색 단계 + 후처리 (검색 화면에서도 사용).
    반환: (최종 결과, 단계·검색기별 결과, 실행 맥락, 마지막 Trace 단계 이름)."""
    ctx = QueryContext(cfg, idx, tracer, question, openai_api_key)
    process_query(ctx)
    results, extra, last = run_retrieval(ctx)
    results, last = run_post(ctx, results, last)
    return results, extra, ctx, last


def run_configured_query(
    question: str, index_version: str, config: dict[str, Any], owner: str, *,
    quick: dict[str, Any] | None = None, generate: bool = True,
    gold_pages: list[tuple[str, int]] | None = None, openai_api_key: str | None = None,
    include_context: bool = False,
) -> dict[str, Any]:
    """공유 인덱스에 맞춘 요청 설정으로 질의하고 설정 변경 안내를 더한다."""
    cfg, notes = config_for_index(config, index_version, quick)
    result = run_query(
        question, cfg, index_version, owner, generate=generate, gold_pages=gold_pages,
        openai_api_key=openai_api_key, include_context=include_context,
    )
    return {**result, "config_notes": notes}


def run_query(question: str, cfg: PipelineConfig, index_version: str, created_by: str = "unknown",
              experiment_id: str | None = None, question_id: str | None = None, generate: bool = True,
              gold_pages: list[tuple[str, int]] | None = None, *, openai_api_key: str | None = None,
              include_context: bool = False, experiment_attempt: str | None = None,
              propagate_errors: bool = False) -> dict[str, Any]:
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
    failure = None
    try:
        with tracer.stage("rag_pipeline", input={"question": question}, config={"config_hash": cfg.config_hash()}):
            checkpoint()
            idx = load_index(index_version)
            mode = cfg.mode
            results: list = []
            last = "query_processing"
            if mode == "rag" or not generate:
                results, extra, ctx, last = retrieve(question, cfg, idx, tracer, openai_api_key=openai_api_key)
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
                    [c for c in idx.leaf_units() if any((c.source_file, p) in gp for p in c.pdf_pages)], start=1)]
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

                resp = call_op(
                    ctx, "generate", g, (messages,), name="llm_generation", after=["prompt_construction"],
                    input_view={"messages": messages, "n_messages": len(messages)}, key_input=None,
                    output_view=lambda v, note: _generation_view(v, ctx.last_cache_hit),
                    summary=lambda v: {k: _generation_view(v, ctx.last_cache_hit)[k]
                                       for k in ("input_tokens", "output_tokens", "latency_ms", "cost_usd")})
                view = _generation_view(resp, ctx.last_cache_hit)
                gen = GenerationResult(provider=g.op, model=g.params.get("model") or "mock",
                                       prompt_version=str(cfg.prompt.params.get("version", cfg.prompt.op)),
                                       mode=mode, messages=messages, answer=resp["text"],
                                       input_tokens=resp["input_tokens"], output_tokens=resp["output_tokens"],
                                       latency_ms=view["latency_ms"], cost_usd=view["cost_usd"],
                                       raw_response=resp["raw"], cached=view["cached"])
                answer = resp["text"]
                report = validate_answer(ctx, answer, labels, records)
                gen.cited_chunk_ids = [c.chunk_id for c in report.citations if c.exists_in_context]
                out["generation"] = gen.model_dump(exclude={"raw_response", "messages"})
                out["messages"] = messages
                out["labels"] = labels
                out["validation"] = report.model_dump()
                out["final_answer"] = answer_with_sources(answer, report)
        status, err = "ok", None
    except Exception as e:
        failure = e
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
        write_json(path, out, work_id=tracer.work_id)
        conn.execute("UPDATE runs SET status=?, total_ms=?, result_path=?, summary=?, error=? WHERE run_id=?",
                     (status, out["total_ms"], path, db.dumps(summary), err, run_id))
    if propagate_errors and failure is not None:
        raise failure
    return out


def _generation_view(resp: dict, cached: bool) -> dict:
    """화면·Trace 용 답변 생성 결과. 캐시에서 온 응답은 이번 실행의 시간·비용을 0 으로 본다."""
    return {"answer": resp["text"], "input_tokens": resp["input_tokens"], "output_tokens": resp["output_tokens"],
            "cost_usd": 0.0 if cached and resp["cost_usd"] is not None else resp["cost_usd"],
            "latency_ms": 0.0 if cached else round(resp["latency_ms"], 1), "cached": cached,
            "notes": list(resp.get("notes") or [])
            + ([f"캐시된 응답 (처음 생성 {resp['latency_ms']:.0f} ms)"] if cached else []),
            # 메시지는 입력에 있으므로 빼고 모델·파라미터만
            "request": {k: v for k, v in (resp["request"] or {}).items() if k != "messages"}}


def validate_answer(ctx: QueryContext, answer: str, labels: dict, records: list) -> ValidationReport:
    """검증 연산자들을 차례로 실행하고 하나의 보고서로 합친다 (첫 보고서 기준, 뒤 보고서의 메모·실패를 더함)."""
    reports: list[ValidationReport] = []
    prev = "llm_generation"
    for step in ctx.cfg.validation:
        checkpoint()
        op = operators.get("validate", step.op)
        name = op.trace_name or step.op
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
