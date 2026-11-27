"""Online Pipeline: 질문 처리 → 검색 단계들 → 후처리 → 문맥 → 프롬프트 → LLM → 검증.

단계 순서는 고정이고, 각 단계의 기법은 설정의 연산자(app/operators)로 고른다.
실행기가 연산자 호출마다 Trace 단계를 열고(입력·출력·설정·앞 단계 기록), 연산자의 캐시 정책에 따라 결과를 재사용한다.
검색 단계가 여러 개면(예: coarse → fine) 뒤 단계는 앞 단계 결과(또는 그 부모·자식) 안에서만 찾는다.

단계 함수(run_retriever, fuse_results, run_post, assemble_context, build_prompt, generate_answer, validate_answer)는
전체 실행(run_query)과 단계별 작업(work_steps)이 함께 쓴다 → 두 경로의 Trace 모양이 같다.

캐시(cfg.cache): 질문 임베딩·검색(벡터/BM25/RRF 각각)·재정렬·LLM 생성 결과를 단계별로 재사용한다.
적중 여부·키·아낀 시간은 stage_traces 와 실행 결과의 "cache" 에 남는다.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from app import operators
from app.cancellation import DeadlineExceeded, JobCancelled, checkpoint
from app.config import PipelineConfig, RetrievalStage, Step
from app.core.http import http_attempts_snapshot
from app.core.validation.citations import answer_with_sources
from app.observability.tracer import SNIPPET_CHARS, VECTOR_HEAD, StageHandle, Tracer, new_id
from app.operators._scope import provider_scope
from app.operators.embed_ops import embed_key
from app.pipeline.index_store import LoadedIndex, ensure_vector_index, load_index
from app.schemas.models import (
    Chunk,
    ContextRecord,
    ExcludedChunk,
    GenerationResult,
    SearchQuery,
    SearchResult,
    ValidationReport,
)
from app.storage import cache, db, index_records, run_records, vector_store
from app.storage.artifacts import write_json

DEFAULT_TOP_K = 10
RETRIEVAL_CACHE_REVISION = 2  # Token boundaries, clause provenance and exclusion tracing.


def to_result(c: Chunk, score: float, rank: int, method: str, details: dict | None = None, *,
              index: str | None = None, vector_row: int | None = None,
              expanded_from: list[str] | None = None) -> SearchResult:
    return SearchResult(**c.provenance(), pdf_page=c.pdf_pages[0], text=c.text, score=score, rank=rank,
                        retrieval_method=method, details=details or {},
                        vector_row=vector_row if vector_row is not None else c.vector_row,
                        index=index, expanded_from=expanded_from or [])


# ---------------------------------------------------------------------------
# 연산자 실행 맥락
# ---------------------------------------------------------------------------
class QueryContext:
    """질문 처리·검색·후처리·답변 연산자가 ctx 로 받는 것.

    실행기가 채우는 값 (연산자는 읽기만 한다)
      cfg, idx, tracer, question, openai_api_key
      query         처리한 질문 (질문 처리 단계 뒤)
      top_k         지금 검색·융합 호출의 Top-K
      allowed       지금 검색 호출의 범위 (앞 단계 결과로 좁힌 청크 ID) 또는 None
      model_filter  지금 검색 호출의 모델명 필터
      weights       지금 융합 호출의 검색기별 가중치 {검색기 라벨: 가중치}
    연산자가 쓰는 도우미
      note          Trace 출력에 덧붙일 메모 (연산자 호출마다 비워지고, 실행기는 OpResult.note 로 돌려준다)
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
        self.excluded_candidates: list[ExcludedChunk] = []
        self.stage: StageHandle | None = None   # 지금 실행 중인 연산자의 Trace 단계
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
        """같은 질문 벡터인지 가리는 키 (임베딩 설정·질문 텍스트·공급자 범위)."""
        step, text = self.query_embedding_input(index)
        op = operators.get("embed", step.op)
        scope = provider_scope(op, op.parse(step.params), self.openai_api_key)
        return cache.make_key("query", text, embed_key(step.op, step.params), *scope)

    def set_query_vector(self, index: str, vector: np.ndarray) -> None:
        """이미 계산해 둔 질문 벡터를 쓰게 한다 (단계별 작업에서 앞 단계 결과를 이어 쓸 때)."""
        self._query_vectors[self.query_embedding_key(index)] = vector

    def query_vector(self, index: str) -> np.ndarray:
        """질문 임베딩 (인덱스의 임베딩 연산자로). 같은 임베딩 설정이면 한 번만 계산·기록한다."""
        key = self.query_embedding_key(index)
        if self.stage is not None and "query_embedding" not in self.stage.after:
            self.stage.after.append("query_embedding")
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
                          "head": [round(float(x), 4) for x in qv[:VECTOR_HEAD]], "cache_hit": bool(found.hit)}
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
        for i, cid in enumerate(self.idx.indexes[index].chunk_ids):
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
        return (" > ".join(hit.section_path) + "\n" + hit.passage) if hit.section_path else hit.passage


# ---------------------------------------------------------------------------
# 연산자 호출 (칸마다의 입출력 어댑터 + 캐시 + Trace)
# ---------------------------------------------------------------------------
def _same(v: Any) -> Any:
    return v


@dataclass(frozen=True)
class SlotIO:
    """칸마다 연산자 결과를 캐시에 넣고 빼는 방법(encode/decode)과 Trace 에 보여 주는 방법.
    output(결과, 메모, 캐시 적중) → Trace 출력(view), summary(결과, view, 입력 인자) → Trace 요약."""
    encode: Callable[[Any], Any] = _same
    decode: Callable[[Any], Any] = _same
    output: Callable[[Any, dict, bool], Any] = lambda v, note, hit: v
    summary: Callable[[Any, Any, tuple], dict] = lambda v, view, args: {}


@dataclass
class OpResult:
    value: Any                  # 연산자 결과
    view: Any                   # Trace 출력 (화면도 같은 모양을 쓴다)
    note: dict[str, Any]        # 연산자가 남긴 메모 (캐시에서 왔으면 처음 계산할 때의 메모)
    cache_hit: bool


def _hits_in(v: list[SearchResult]) -> list[dict]:
    return [h.model_dump() for h in v]


def _hits_out(v: list[dict]) -> list[SearchResult]:
    return [SearchResult.model_validate(h) for h in v]


def _fingerprint(hits: list[SearchResult]) -> list:
    return [[h.chunk_id, round(h.score, 6), h.rank, h.details, h.expanded_from] for h in hits]


def _brief(results: list[SearchResult]) -> list[dict]:
    """Trace 기록용 결과 요약: 순위·점수와 함께 '어디의 무슨 내용인지'(출처·본문 앞부분)를 남긴다."""
    return [{"rank": r.rank, "chunk_id": r.chunk_id, "score": round(r.score, 5), "method": r.retrieval_method,
             "source_file": r.source_file, "pdf_pages": r.pdf_pages, "section": r.section_title,
             "models": r.applicable_models, "vector_row": r.vector_row, "level": r.level, "index": r.index,
             "parent_id": r.parent_id, "expanded_from": r.expanded_from, "details": r.details,
             "text": r.text[:SNIPPET_CHARS] + ("…" if len(r.text) > SNIPPET_CHARS else "")} for r in results]


def _hits_view(v: list[SearchResult], note: dict, hit: bool) -> dict:
    return {**note, "results": _brief(v)}


def _both(h: SearchResult) -> bool:
    return sum(bool(rank) for rank in h.details.get("ranks", {}).values()) > 1


def generation_view(resp: dict, cached: bool) -> dict:
    """화면·Trace 용 답변 생성 결과. 캐시에서 온 응답은 이번 실행의 시간·비용을 0 으로 본다."""
    return {"answer": resp["text"], "input_tokens": resp["input_tokens"], "output_tokens": resp["output_tokens"],
            "cost_usd": 0.0 if cached and resp["cost_usd"] is not None else resp["cost_usd"],
            "latency_ms": 0.0 if cached else round(resp["latency_ms"], 1), "cached": cached,
            "notes": list(resp.get("notes") or [])
            + ([f"캐시된 응답 (처음 생성 {resp['latency_ms']:.0f} ms)"] if cached else []),
            # 메시지는 입력에 있으므로 빼고 모델·파라미터만
            "request": {k: v for k, v in (resp["request"] or {}).items() if k != "messages"}}


SLOT_IO: dict[str, SlotIO] = {
    "retrieve": SlotIO(_hits_in, _hits_out, _hits_view,
                       lambda v, view, args: {"n": len(v), "top_score": v[0].score if v else None}),
    "fuse": SlotIO(_hits_in, _hits_out, _hits_view,
                   lambda v, view, args: {"n": len(v), "both": sum(_both(h) for h in v)}),
    "post": SlotIO(_hits_in, _hits_out, _hits_view,
                   lambda v, view, args: {"n_in": len(args[0]), "n": len(v),
                                          "moved": sum(1 for item in view.get("rank_changes", []) if item["rank_change"]),
                                          "excluded": len(view.get("excluded", [])),
                                          "expanded": sum(1 for h in v if h.expanded_from)}),
    # 프롬프트에 쓸 청크 전문과 출처를 Trace에 남긴다.
    "context": SlotIO(output=lambda v, note, hit: {"included": [c.model_dump() for c in v[0]],
                                                   "excluded": [e.model_dump() for e in v[1]]},
                      summary=lambda v, view, args: {"included": len(v[0]), "excluded": len(v[1]),
                                                     "tokens": sum(c.token_count for c in v[0])}),
    "prompt": SlotIO(output=lambda v, note, hit: {"messages": v[0], "labels": v[1]}),
    "generate": SlotIO(output=lambda v, note, hit: generation_view(v, hit),
                       summary=lambda v, view, args: {k: view[k] for k in ("input_tokens", "output_tokens",
                                                                           "latency_ms", "cost_usd")}),
}


def _post_audit(before: list[SearchResult], after: list[SearchResult], step: Step) -> dict:
    """Use actual stage input/output ranks, not stale metadata from an earlier post step."""
    old = {h.chunk_id: h for h in before}
    represented = {cid for h in after for cid in [h.chunk_id, *h.expanded_from]}
    changes = [{"chunk_id": h.chunk_id, "from_rank": old[h.chunk_id].rank, "to_rank": h.rank,
                "rank_change": old[h.chunk_id].rank - h.rank} for h in after if h.chunk_id in old]
    if step.op == "min_score":
        reason = f"below_min_score({step.params.get('min_score', 0)})"
    elif step.op == "rerank_rrf":
        reason = f"beyond_rerank_rrf_top_k({len(after)})"
    elif step.op in {"mmr", "rerank", "limit"}:
        reason = f"beyond_{step.op}_top_k({step.params.get('top_k')})"
    else:
        reason = f"removed_by:{step.op}"
    return {"rank_changes": changes,
            "excluded": [{"chunk_id": h.chunk_id, "rank": h.rank, "score": h.score, "reason": reason}
                         for h in before if h.chunk_id not in represented]}


def _context_exclusions(ctx: QueryContext, value: tuple) -> tuple:
    records, excluded = value
    represented = {cid for record in records for cid in [record.chunk_id, *record.expanded_from]}
    known = {e.chunk_id for e in excluded}
    prior = [e for e in ctx.excluded_candidates if e.chunk_id not in known and e.chunk_id not in represented]
    return records, [*excluded, *prior]


def _cost(stored: dict) -> float | None:
    return stored["v"].get("cost_usd") if isinstance(stored["v"], dict) else None


def call_op(ctx: QueryContext, slot: str, step: Step, args: tuple, *, name: str, after: list[str] | None,
            input_view: Any, key_input: Any = None) -> OpResult:
    """연산자 하나 실행: Trace 단계 열기 → (캐시 확인) → 실행 → 입력·출력 기록.
    캐시에는 결과와 함께 연산자가 남긴 메모(ctx.note)를 저장해, 적중해도 Trace 가 같게 보인다.
    캐시 키 = 연산자의 cache_key 또는 (칸, 연산자, 파라미터, key_input) + 공급자 범위(provider_scoped)."""
    checkpoint()
    op = operators.get(slot, step.op)
    p = op.parse(step.params)
    io = SLOT_IO.get(slot, SlotIO())
    with ctx.tracer.stage(name, input=input_view, config=step, after=after, operator=f"{slot}.{step.op}") as st:
        ctx.note, ctx.stage = {}, st

        def compute() -> dict:
            value = op.fn(*args, p, ctx)
            if slot == "context":
                value = _context_exclusions(ctx, value)
            return {"v": io.encode(value), "note": dict(ctx.note)}

        try:
            if op.cache:
                parts = op.cache_key(*args, p, ctx) if op.cache_key else (slot, step.op, step.params, key_input)
                if slot in {"retrieve", "fuse", "post"}:
                    parts = (RETRIEVAL_CACHE_REVISION, *parts)
                found = cache.cached(op.cache, ctx.cfg.cache.mode_for(op.cache),
                                     (*parts, *provider_scope(op, p, ctx.openai_api_key)), compute, cost_of=_cost)
                st.mark_cache(found.hit, found.key, found.saved_ms, found.saved_cost)
                stored, hit = found.value, bool(found.hit)
            else:
                stored, hit = compute(), False
        except BaseException as exc:
            attempts = getattr(exc, "http_attempts", None)
            if attempts is not None:
                records = http_attempts_snapshot(attempts)
                st.output = {**(st.output if isinstance(st.output, dict) else {}), "http_attempts": records}
                st.summary = {**st.summary, "http_attempt_count": len(records)}
            raise
        finally:
            ctx.note, ctx.stage = {}, None
        value = io.decode(stored["v"])
        view = io.output(value, stored["note"], hit)
        if slot == "post":
            view = {**view, **_post_audit(args[0], value, step)}
        elif slot == "fuse" and "excluded" not in view:
            kept = {h.chunk_id for h in value}
            missing = {h.chunk_id: h for results in args[0].values() for h in results if h.chunk_id not in kept}
            view["excluded"] = [{"chunk_id": h.chunk_id, "reason": f"beyond_fusion_top_k({ctx.top_k})"}
                                for h in missing.values()]
        if slot in {"fuse", "post"}:
            for item in view.get("excluded", []):
                ctx.excluded_candidates.append(ExcludedChunk(chunk_id=item["chunk_id"],
                    reason=f"{name}:{item['reason']}"))
        st.output = view
        st.summary = {**io.summary(value, view, args), **({"cache_hit": hit} if op.cache else {})}
    return OpResult(value, view, stored["note"], hit)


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


def trace_name(slot: str, op: str) -> str:
    """연산자의 Trace 단계 이름 (선언한 trace_name, 없으면 연산자 이름)."""
    return operators.get(slot, op).trace_name or op


def retriever_labels(stage: RetrievalStage) -> list[tuple[str, str]]:
    """검색기마다 (라벨, Trace 단계 이름). 같은 연산자가 둘 이상이면 ':인덱스' 를 붙여 구분한다.
    라벨은 융합 입력·가중치의 키, 단계 이름은 연산자의 trace_name 기준."""
    ops = [r.op for r in stage.retrievers]
    out = []
    for r in stage.retrievers:
        suffix = f":{r.params['index']}" if ops.count(r.op) > 1 else ""
        out.append((r.op + suffix, trace_name("retrieve", r.op) + suffix))
    return out


def run_retriever(ctx: QueryContext, step: Step, name: str, after: list[str], *, top_k: int,
                  model_filter: list[str], allowed: set[str] | None = None,
                  scope_note: dict | None = None) -> OpResult:
    """검색기 하나 실행. top_k·model_filter·allowed 는 이 호출 동안 연산자가 ctx 에서 읽는다."""
    ctx.top_k, ctx.model_filter, ctx.allowed = top_k, model_filter, allowed
    key_input = {"q": ctx.query.normalized, "iv": ctx.idx.index_version, "k": top_k, "filter": model_filter,
                 "scope": sorted(allowed) if allowed is not None else None}
    if operators.get("retrieve", step.op).needs_embedding:
        key_input["query_embedding"] = ctx.query_embedding_key(step.params["index"])
    return call_op(
        ctx, "retrieve", step, (ctx.query,), name=name, after=after,
        input_view={"query": ctx.query.normalized, "top_k": step.params.get("top_k") or top_k,
                    "filter": model_filter, "scope": scope_note, "index": step.params.get("index")},
        key_input=key_input)


def fuse_results(ctx: QueryContext, step: Step | None, lists: dict[str, list[SearchResult]], *, top_k: int,
                 weights: dict[str, float], name: str, after: list[str]) -> list[SearchResult]:
    """검색기 결과 합치기. 융합 연산자가 없으면 첫 검색기 결과의 앞 top_k 개."""
    ctx.excluded_candidates = []  # Only the final search stage feeds context assembly.
    if step is None:
        hits = next(iter(lists.values()))
        ctx.excluded_candidates = [ExcludedChunk(chunk_id=h.chunk_id, reason=f"search:beyond_top_k({top_k})")
                                   for h in hits[top_k:]]
        return hits[:top_k]
    ctx.top_k, ctx.weights = top_k, weights
    return call_op(
        ctx, "fuse", step, (lists,), name=name, after=after,
        input_view={k: [h.chunk_id for h in v] for k, v in lists.items()},
        key_input={"lists": {k: _fingerprint(v) for k, v in lists.items()}, "k": top_k, "weights": weights}).value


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
        model_filter = q.model_filter if stage.use_model_filter else []
        allowed = None
        after = ["query_processing"]
        scope_note = None
        if stage.scope:
            allowed = ctx.idx.scope_ids([h.chunk_id for h in by_stage[stage.scope]], level)
            after.append(last_node[stage.scope])
            scope_note = {"from": stage.scope, "level": level, "n_allowed": len(allowed)}
        labels = retriever_labels(stage)
        names = [prefix + name for _, name in labels]
        lists: dict[str, list[SearchResult]] = {}
        for r, (label, _), name in zip(stage.retrievers, labels, names):
            lists[label] = run_retriever(ctx, r, name, list(after), top_k=stage.top_k, model_filter=model_filter,
                                         allowed=allowed, scope_note=scope_note).value
            extra[f"{prefix}{label}"] = lists[label]
        fname = prefix + trace_name("fuse", stage.fuse.op) if stage.fuse is not None else names[0]
        weights = {label: r.params.get("weight", 1.0) for (label, _), r in zip(labels, stage.retrievers)}
        results = fuse_results(ctx, stage.fuse, lists, top_k=stage.top_k, weights=weights, name=fname, after=names)
        last_node[stage.name] = fname
        by_stage[stage.name] = results
        if many:
            extra[stage.name] = results
    return results, extra, last_node[cfg.retrieval[-1].name]


def run_post(ctx: QueryContext, hits: list[SearchResult], after: str) -> tuple[list[SearchResult], str]:
    seen: dict[str, int] = {}
    for step in ctx.cfg.post:
        base = trace_name("post", step.op)
        seen[base] = seen.get(base, 0) + 1
        name = base if seen[base] == 1 else f"{base}#{seen[base]}"
        hits = call_op(
            ctx, "post", step, (hits,), name=name, after=[after],
            input_view={"query": ctx.query.normalized, "candidates": [h.chunk_id for h in hits]},
            key_input={"q": ctx.query.normalized, "iv": ctx.idx.index_version, "hits": _fingerprint(hits)}).value
        after = name
    return hits, after


def assemble_context(ctx: QueryContext, hits: list[SearchResult], after: list[str] | None
                     ) -> tuple[list[ContextRecord], list[ExcludedChunk]]:
    """문맥 구성 (Trace 단계: context_assembly)."""
    return call_op(ctx, "context", ctx.cfg.context, (hits,), name="context_assembly", after=after,
                   input_view={"n_results": len(hits), "results": [h.chunk_id for h in hits]}).value


def build_prompt(ctx: QueryContext, question: str, records: list[ContextRecord], after: list[str]
                 ) -> tuple[list[dict], dict]:
    """프롬프트 작성 (Trace 단계: prompt_construction). 반환: (메시지, {라벨: chunk_id})."""
    return call_op(ctx, "prompt", ctx.cfg.prompt, (question, records), name="prompt_construction", after=after,
                   input_view={"question": question, "n_records": len(records)}).value


def generate_answer(ctx: QueryContext, messages: list[dict]) -> OpResult:
    """답변 생성 (Trace 단계: llm_generation). value 는 공급자 응답, view 는 generation_view."""
    return call_op(ctx, "generate", ctx.cfg.generation, (messages,), name="llm_generation",
                   after=["prompt_construction"], input_view={"messages": messages, "n_messages": len(messages)},
                   key_input=messages)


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


@dataclass(frozen=True)
class QueryRequest:
    """질문 1개 실행 요청.

    generate=False 면 검색까지만. gold_pages 는 gold_context 모드의 정답 쪽 [(파일, 쪽)].
    include_context 면 답변을 만들지 않아도 문맥 구성까지 실행한다.
    propagate_errors 면 실패를 기록한 뒤 예외를 다시 던진다 (취소·시간 초과는 항상 다시 던진다)."""
    question: str
    cfg: PipelineConfig
    index_version: str
    created_by: str = "unknown"
    experiment_id: str | None = None
    experiment_attempt: str | None = None
    question_id: str | None = None
    generate: bool = True
    gold_pages: list[tuple[str, int]] | None = None
    openai_api_key: str | None = field(default=None, repr=False)
    shared_submission: bool = False
    include_context: bool = False
    propagate_errors: bool = False


def run_query(question: str, cfg: PipelineConfig, index_version: str, created_by: str = "unknown",
              **options: Any) -> dict[str, Any]:
    """질문 1개 실행 (execute 의 짧은 형태). options 는 QueryRequest 의 나머지 필드."""
    return execute(QueryRequest(question, cfg, index_version, created_by, **options))


def execute(req: QueryRequest) -> dict[str, Any]:
    """질문 1개 실행. 반환 dict 는 SQLite 산출물(runs/<run_id>.json)에도 저장된다."""
    cfg, question = req.cfg, req.question
    run_id = new_id("run")
    index_row = index_records.get_index_row(req.index_version)
    tracer = Tracer(stage_type="online", run_id=run_id,
                    work_id=index_row["work_id"] if index_row and not req.shared_submission else None)
    run_records.create_run(run_id, trace_id=tracer.trace_id, question=question, created_by=req.created_by,
                           config_hash=cfg.config_hash(), index_version=req.index_version,
                           experiment_id=req.experiment_id, experiment_attempt=req.experiment_attempt,
                           question_id=req.question_id)
    t0 = time.perf_counter()
    out: dict[str, Any] = {"run_id": run_id, "trace_id": tracer.trace_id, "question": question,
                           "index_version": req.index_version, "config": cfg.model_dump(),
                           "config_hash": cfg.config_hash()}
    failure: BaseException | None = None
    try:
        with tracer.stage("rag_pipeline", input={"question": question}, config={"config_hash": cfg.config_hash()}):
            _run_stages(req, tracer, out)
        status, err = "ok", None
    except (JobCancelled, DeadlineExceeded) as e:
        failure, status, err = e, "cancelled", f"{type(e).__name__}: {e}"
    except Exception as e:
        failure, status, err = e, "error", f"{type(e).__name__}: {e}"
        out["error"] = err
    _finish_run(run_id, tracer, cfg, out, time.perf_counter() - t0, status, err)
    if isinstance(failure, (JobCancelled, DeadlineExceeded)) or (req.propagate_errors and failure is not None):
        raise failure
    return out


def _run_stages(req: QueryRequest, tracer: Tracer, out: dict[str, Any]) -> None:
    """질문 처리 → 검색 → 후처리 → 문맥 → 프롬프트 → 생성 → 검증. 결과를 out 에 채운다."""
    cfg, question, mode = req.cfg, req.question, req.cfg.mode
    checkpoint()
    idx = load_index(req.index_version)
    results: list[SearchResult] = []
    last = "query_processing"
    if mode == "rag" or not req.generate:
        results, extra, ctx, last = retrieve(question, cfg, idx, tracer, openai_api_key=req.openai_api_key)
        out["retrieval"] = [r.model_dump() for r in results]
        out["retrieval_stages"] = {k: [r.model_dump() for r in v] for k, v in extra.items()}
    else:
        ctx = QueryContext(cfg, idx, tracer, question, req.openai_api_key)
        process_query(ctx)
    out["query"] = ctx.query.model_dump()
    if mode == "gold_context" and req.gold_pages:
        gp = set(req.gold_pages)
        gold = [c for c in idx.leaf_units() if any((c.source_file, p) in gp for p in c.pdf_pages)]
        results = [to_result(c, 1.0, i, "gold", {}) for i, c in enumerate(gold, start=1)]
        out["retrieval"] = [r.model_dump() for r in results]

    records: list[ContextRecord] = []
    if (req.generate or req.include_context) and mode != "llm_only":
        records, excluded = assemble_context(ctx, results, after=[last])
        out["context"] = [c.model_dump() for c in records]
        out["excluded"] = [e.model_dump() for e in excluded]
    if not req.generate:
        return
    messages, labels = build_prompt(ctx, question, records,
                                    after=["context_assembly" if mode != "llm_only" else "query_processing"])
    answered = generate_answer(ctx, messages)
    resp, view = answered.value, answered.view
    report = validate_answer(ctx, resp["text"], labels, records)
    gen = GenerationResult(provider=cfg.generation.op, model=resp["request"].get("model", ""),
                           prompt_version=str(cfg.prompt.params.get("version", cfg.prompt.op)),
                           mode=mode, messages=messages, answer=resp["text"],
                           input_tokens=resp["input_tokens"], output_tokens=resp["output_tokens"],
                           latency_ms=view["latency_ms"], cost_usd=view["cost_usd"],
                           raw_response=resp["raw"], cached=view["cached"],
                           cited_chunk_ids=[c.chunk_id for c in report.citations if c.exists_in_context])
    out["generation"] = gen.model_dump(exclude={"raw_response", "messages"})
    out["messages"] = messages
    out["labels"] = labels
    out["validation"] = report.model_dump()
    out["final_answer"] = answer_with_sources(resp["text"], report)


def _finish_run(run_id: str, tracer: Tracer, cfg: PipelineConfig, out: dict[str, Any], elapsed_s: float,
                status: str, err: str | None) -> None:
    """실행 결과(시간·캐시·요약)를 out 에 더하고 산출물과 runs 행을 함께 저장한다."""
    out["total_ms"] = elapsed_s * 1000
    out["stage_timings_ms"] = {k: round(v, 1) for k, v in tracer.timings.items()}
    out["cache"] = tracer.cache
    out["cache_policy"] = cfg.cache.model_dump()
    path = f"runs/{run_id}.json"
    summary = {"validation": out.get("validation", {}).get("status"),
               "n_results": len(out.get("retrieval", [])),
               "tokens": [out.get("generation", {}).get("input_tokens"), out.get("generation", {}).get("output_tokens")],
               "cache_hits": sum(1 for c in tracer.cache.values() if c["hit"]),
               "cache_saved_ms": round(sum(c["saved_ms"] or 0 for c in tracer.cache.values() if c["hit"]), 1)}
    with db.transaction():
        write_json(path, out, work_id=tracer.work_id)
        run_records.finish_run(run_id, status=status, total_ms=out["total_ms"], result_path=path, summary=summary,
                               error=err)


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
