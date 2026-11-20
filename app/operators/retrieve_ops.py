"""검색기 (slot="retrieve")와 융합 (slot="fuse").

검색기는 한 인덱스(params.index)를 대상으로 찾는다. 실행기가 넣어 주는 것:
  ctx.top_k (단계 Top-K), ctx.allowed (범위: 앞 단계 결과로 좁힌 청크 ID 집합 또는 None),
  ctx.model_filter (모델명 필터), ctx.query_vector(index) (질문 임베딩, 캐시·Trace 포함)
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.core.fusion.rrf import rrf_fuse
from app.core.retrieval.tokenizer import tokenize
from app.operators import operator
from app.schemas.models import SearchResult


class _Base(BaseModel):
    index: str = Field("chunk", title="인덱스", json_schema_extra={"x-ref": "index"})
    top_k: int | None = Field(None, ge=1, le=500, title="후보 수", description="비우면 검색 단계의 Top-K")
    weight: float = Field(1.0, ge=0, le=10, title="융합 가중치", description="검색기가 둘 이상일 때 융합에서의 비중")


class DenseParams(_Base):
    exact: bool = Field(False, title="정확 검색", description="HNSW 대신 전수 비교. 느리지만 정확합니다.")


@operator("retrieve", "dense", "벡터 검색 (Dense)", DenseParams, "질문 임베딩과 코사인 유사도가 높은 청크를 찾습니다.",
          cache="retrieval", trace_name="dense_retrieval")
def dense(q, p: DenseParams, ctx) -> list[SearchResult]:
    k = p.top_k or ctx.top_k
    qv = ctx.query_vector(p.index)
    hits, request = ctx.vector_search(p.index, qv, k, p.exact)
    ctx.note["request"] = request
    return [ctx.result(h["chunk_id"], h["score"], i, "dense", {"cosine": round(h["score"], 4)}, index=p.index,
                       vector_row=h.get("vector_row"))
            for i, h in enumerate(hits, start=1) if h["chunk_id"] in ctx.idx.by_id]


class BM25Params(_Base):
    k1: float = Field(1.5, ge=0, le=10, title="k1", description="단어 빈도 포화 정도")
    b: float = Field(0.75, ge=0, le=1, title="b", description="문서 길이 보정 (0~1)")
    tokenizer: Literal["kiwi", "whitespace", "char_bigram"] = Field("kiwi", title="토크나이저")
    idf: Literal["lucene", "okapi"] = Field("lucene", title="IDF")


@operator("retrieve", "bm25", "BM25 (키워드)", BM25Params, "질문 단어가 많이, 드물게 나오는 청크를 찾습니다.",
          cache="retrieval", trace_name="bm25_retrieval")
def bm25(q, p: BM25Params, ctx) -> list[SearchResult]:
    from app.pipeline.index_store import load_bm25

    k = p.top_k or ctx.top_k
    bm = load_bm25(ctx.idx.index_version, p.tokenizer, p.k1, p.b, p.idf, index=p.index)
    ids = ctx.idx.index_unit_ids(p.index)
    toks = tokenize(q.normalized, p.tokenizer)
    allowed = ctx.allowed_positions(p.index)
    hits = bm.search(toks, k, allowed)
    ctx.note.update({"query_tokens": toks, "term_stats": bm.query_term_stats(toks), "avgdl": round(bm.avgdl, 1)})
    return [ctx.result(ids[h["idx"]], h["score"], i, "bm25",
                       {"contributions": h["contributions"], "doc_len": h["doc_len"], "avgdl": round(bm.avgdl, 1)},
                       index=p.index)
            for i, h in enumerate(hits, start=1)]


# ---------------------------------------------------------------------------
# 융합
# ---------------------------------------------------------------------------
class RRFParams(BaseModel):
    k: int = Field(60, ge=1, le=1000, title="RRF k", description="클수록 순위 차이를 완만하게 합칩니다.")


@operator("fuse", "rrf", "RRF (순위 합치기)", RRFParams, "검색기마다의 순위로 점수를 매겨 합칩니다. 점수 척도가 달라도 됩니다.",
          cache="retrieval", trace_name="rrf_fusion")
def rrf(lists: dict[str, list[SearchResult]], p: RRFParams, ctx) -> list[SearchResult]:
    objs: dict[str, SearchResult] = {}
    for results in lists.values():
        for r in results:
            objs.setdefault(r.chunk_id, r)
    fused = rrf_fuse({k: [r.chunk_id for r in v] for k, v in lists.items()}, k=p.k, weights=ctx.weights, top_k=ctx.top_k)
    ctx.note["fused"] = fused
    return [objs[f["chunk_id"]].model_copy(update={
        "score": f["rrf_score"], "rank": f["final_rank"], "retrieval_method": "hybrid_rrf",
        "details": {"ranks": f["ranks"], "contributions": {k: round(v, 5) for k, v in f["contributions"].items()}}})
        for f in fused]


class WeightedParams(BaseModel):
    normalize: Literal["minmax", "zscore", "none"] = Field("minmax", title="점수 정규화",
                                                           description="검색기마다 점수 척도가 다르므로 맞춘 뒤 가중합합니다.")


@operator("fuse", "weighted", "점수 가중합", WeightedParams, "검색기 점수를 정규화해 가중치대로 더합니다.",
          cache="retrieval", trace_name="weighted_fusion")
def weighted(lists: dict[str, list[SearchResult]], p: WeightedParams, ctx) -> list[SearchResult]:
    total: dict[str, float] = {}
    parts: dict[str, dict[str, float]] = {}
    objs: dict[str, SearchResult] = {}
    for label, results in lists.items():
        scores = [r.score for r in results]
        if not scores:
            continue
        if p.normalize == "minmax":
            lo, hi = min(scores), max(scores)
            norm = [(s - lo) / (hi - lo) if hi > lo else 1.0 for s in scores]
        elif p.normalize == "zscore":
            mean = sum(scores) / len(scores)
            sd = (sum((s - mean) ** 2 for s in scores) / len(scores)) ** 0.5 or 1.0
            norm = [(s - mean) / sd for s in scores]
        else:
            norm = scores
        w = ctx.weights.get(label, 1.0)
        for r, s in zip(results, norm):
            objs.setdefault(r.chunk_id, r)
            total[r.chunk_id] = total.get(r.chunk_id, 0.0) + w * s
            parts.setdefault(r.chunk_id, {})[label] = round(w * s, 5)
    order = sorted(total, key=lambda c: (-total[c], c))[:ctx.top_k]
    return [objs[c].model_copy(update={"score": total[c], "rank": i, "retrieval_method": "hybrid_weighted",
                                       "details": {"contributions": parts[c]}})
            for i, c in enumerate(order, start=1)]
