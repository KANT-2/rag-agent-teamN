"""검색기 (slot="retrieve")와 융합 (slot="fuse").

검색기는 한 인덱스(params.index)를 대상으로 찾는다. 실행기가 넣어 주는 것:
  ctx.top_k (단계 Top-K), ctx.allowed (범위: 앞 단계 결과로 좁힌 청크 ID 집합 또는 None),
  ctx.model_filter (모델명 필터), ctx.query_vector(index) (질문 임베딩, 캐시·Trace 포함)
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from app.core.fusion.normalize import minmax, zscore
from app.core.fusion.rrf import rrf_fuse
from app.operators.retrieval_tokenizers import tokenize, tokenizer_override
from app.core.parsing.models_detect import QUERY_MODEL_RE
from app.operators import operator
from app.schemas.models import SearchResult


class RetrieverParams(BaseModel):
    index: str = Field("chunk", title="인덱스", json_schema_extra={"x-ref": "index"})
    top_k: int | None = Field(None, ge=1, le=500, title="후보 수", description="비우면 검색 단계의 Top-K")
    weight: float = Field(1.0, ge=0, le=10, title="융합 가중치", description="검색기가 둘 이상일 때 융합에서의 비중")


class DenseParams(RetrieverParams):
    exact: bool = Field(False, title="정확 검색", description="HNSW 대신 전수 비교. 느리지만 정확합니다.")


@operator("retrieve", "dense", "벡터 검색 (Dense)", DenseParams, "질문 임베딩과 코사인 유사도가 높은 청크를 찾습니다.",
          cache="retrieval", trace_name="dense_retrieval", needs_embedding=True)
def dense(q, p: DenseParams, ctx) -> list[SearchResult]:
    k = p.top_k or ctx.top_k
    qv = ctx.query_vector(p.index)
    hits, request = ctx.vector_search(p.index, qv, k, p.exact)
    ctx.note["request"] = request
    return [ctx.result(h["chunk_id"], h["score"], i, "dense", {"cosine": round(h["score"], 4)}, index=p.index,
                       vector_row=h.get("vector_row"))
            for i, h in enumerate(hits, start=1) if h["chunk_id"] in ctx.idx.by_id]


class BM25Params(RetrieverParams):
    k1: float = Field(1.5, ge=0, le=10, title="k1", description="단어 빈도 포화 정도")
    b: float = Field(0.75, ge=0, le=1, title="b", description="문서 길이 보정 (0~1)")
    tokenizer: Literal["kiwi", "kiwi_v3", "whitespace", "char_bigram"] = Field("kiwi", title="토크나이저",
        description="kiwi는 기존 방식, kiwi_v3는 접두사 의미 보존과 Wi-Fi 표기 통일을 적용합니다.")
    idf: Literal["lucene", "okapi"] = Field("lucene", title="IDF")
    split_clauses: bool = Field(False, title="복합 질문의 절별 검색", exclude_if=lambda v: not v,
                               description="원질문을 유지하고 문장·쉼표·연결어로 나눈 절을 함께 검색합니다. 외부 모델을 호출하지 않습니다.")
    max_clauses: int = Field(3, ge=1, le=5, title="추가 질의 상한", exclude_if=lambda v: v == 3)
    min_clause_tokens: int = Field(3, ge=2, le=10, title="절의 최소 내용 토큰", exclude_if=lambda v: v == 3)
    model_terms: Literal["include", "filter_only"] = Field("include", title="모델명 검색어",
        exclude_if=lambda v: v == "include", description="filter_only는 실제 모델 필터가 적용된 경우에만 모델명 토큰을 검색어에서 뺍니다.")


def _bm25_index(p: BM25Params, idx):
    override = tokenizer_override(p.tokenizer)
    kwargs = {"tokenize_many_fn": override} if override is not None else {}
    return idx.bm25(p.index, p.tokenizer, p.k1, p.b, p.idf, **kwargs)


def _load_bm25(p: BM25Params, idx) -> None:
    _bm25_index(p, idx)


@operator("retrieve", "bm25", "BM25 (키워드)", BM25Params, "질문 단어가 많이, 드물게 나오는 청크를 찾습니다.",
          cache="retrieval", trace_name="bm25_retrieval", warmup=_load_bm25)
def bm25(q, p: BM25Params, ctx) -> list[SearchResult]:
    k = p.top_k or ctx.top_k
    bm = _bm25_index(p, ctx.idx)
    ids = ctx.idx.indexes[p.index].chunk_ids
    queries = _bm25_queries(q.normalized, p, ctx.model_filter)
    allowed = ctx.allowed_positions(p.index)
    ranked = {label: bm.search(tokens, k, allowed) for label, _, tokens in queries}
    full = ranked["full"]
    ctx.note.update({"query_tokens": queries[0][2], "term_stats": bm.query_term_stats(queries[0][2]),
                     "avgdl": round(bm.avgdl, 1)})
    if len(queries) == 1:
        return [ctx.result(ids[h["idx"]], h["score"], i, "bm25",
                           {"contributions": h["contributions"], "doc_len": h["doc_len"], "avgdl": round(bm.avgdl, 1)},
                           index=p.index)
                for i, h in enumerate(full, start=1)]

    # Keep the original query twice as influential as each bounded, deduplicated clause.
    fused = rrf_fuse({label: [h["chunk_id"] for h in hits] for label, hits in ranked.items()},
                     weights={"full": 2.0}, top_k=None)
    by_id = {h["chunk_id"]: h for hits in ranked.values() for h in hits}
    matches: dict[str, list[dict]] = {}
    for label, text, tokens in queries[1:]:
        meaningful = _content_tokens(tokens)
        for rank, h in enumerate(ranked[label], start=1):
            common = meaningful.intersection(h["contributions"])
            matches.setdefault(h["chunk_id"], []).append({
                "query": text, "rank": rank, "score": h["score"],
                "matched_tokens": sorted(common), "query_tokens": sorted(meaningful),
                "coverage": len(common) / len(meaningful) if meaningful else 0.0})
    # Retain only well-supported clause winners in the candidate pool. This does not
    # force them into the final context; that is a separate, opt-in post operator.
    protected = {cid for cid, entries in matches.items() if any(_supported_clause(m) for m in entries)}
    kept = _keep_protected(fused, protected, k)
    ctx.note["queries"] = [{"label": label, "query": text, "tokens": tokens, "n": len(ranked[label])}
                            for label, text, tokens in queries]
    ctx.note["clause_candidates"] = sorted(protected)
    return [ctx.result(f["chunk_id"], f["rrf_score"], i, "bm25",
                       {"query_ranks": f["ranks"], "clause_hits": matches.get(f["chunk_id"], []),
                        "contributions": by_id[f["chunk_id"]]["contributions"],
                        "doc_len": by_id[f["chunk_id"]]["doc_len"], "avgdl": round(bm.avgdl, 1)}, index=p.index)
            for i, f in enumerate(kept, start=1)]


# Conservative surface boundaries: no model/code fragments, decimal points or bare 'and'.
_CLAUSE_BOUNDARY = re.compile(r"[?!！？;；]+\s*|(?<!\d)[,.]\s+(?!\d)|\s+(?:그리고|또한|아울러|반면에?|also|and also)\s+", re.I)
_QUESTION_WORDS = {"무엇", "어떻게", "얼마", "몇", "되", "있", "하", "수", "알리", "주", "그리고", "또한"}


def _content_tokens(tokens: list[str]) -> set[str]:
    return {t for t in tokens if t not in _QUESTION_WORDS and QUERY_MODEL_RE.fullmatch(t) is None}


def _bm25_queries(text: str, p: BM25Params, model_filter: list[str]) -> list[tuple[str, str, list[str]]]:
    def words(value: str) -> list[str]:
        tokens = tokenize(value, p.tokenizer)
        if p.model_terms == "filter_only" and model_filter:
            known = {m.upper() for m in model_filter}
            tokens = [t for t in tokens if t.upper() not in known]
        return tokens

    full = words(text)
    out = [("full", text, full)]
    if not p.split_clauses:
        return out
    seen = {frozenset(full)}
    for part in _CLAUSE_BOUNDARY.split(text):
        part = part.strip(" ,.;!?\n")
        tokens = words(part)
        key = frozenset(tokens)
        if key in seen or len(_content_tokens(tokens)) < p.min_clause_tokens:
            continue
        seen.add(key)
        out.append((f"clause_{len(out)}", part, tokens))
        if len(out) > max(2, p.max_clauses):
            break
    # Require two meaningful clauses before applying the configured query cap.
    return out[:p.max_clauses + 1] if len(out) > 2 else [("full", text, full)]


def _supported_clause(match: dict) -> bool:
    return (match.get("rank") == 1 and match.get("score", 0) > 0
            and len(match.get("matched_tokens", [])) >= 2 and match.get("coverage", 0) >= 0.5)


def _keep_protected(fused: list[dict], protected: set[str], top_k: int) -> list[dict]:
    # The budget is a hard cap even if all clause winners cannot fit.
    winners = [f for f in fused if f["chunk_id"] in protected][:top_k]
    keep = {f["chunk_id"] for f in winners}
    for f in fused:
        if len(keep) >= top_k:
            break
        keep.add(f["chunk_id"])
    return [f for f in fused if f["chunk_id"] in keep]


def _clause_hits(lists: dict[str, list[SearchResult]]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for label, hits in lists.items():
        for hit in hits:
            out.setdefault(hit.chunk_id, []).extend({**m, "retriever": label} for m in hit.details.get("clause_hits", []))
    return out


# ---------------------------------------------------------------------------
# 융합
# ---------------------------------------------------------------------------
class RRFParams(BaseModel):
    k: int = Field(60, ge=1, le=1000, title="RRF k", description="클수록 순위 차이를 완만하게 합칩니다.")
    preserve_clause_hits: bool = Field(False, title="지원되는 절별 후보 보존", exclude_if=lambda v: not v,
                                       description="내용 토큰 2개 이상·절 토큰 절반 이상이 맞는 절별 1위를 후보 상한 안에서 보존합니다.")


@operator("fuse", "rrf", "RRF (순위 합치기)", RRFParams, "검색기마다의 순위로 점수를 매겨 합칩니다. 점수 척도가 달라도 됩니다.",
          cache="retrieval", trace_name="rrf_fusion")
def rrf(lists: dict[str, list[SearchResult]], p: RRFParams, ctx) -> list[SearchResult]:
    objs: dict[str, SearchResult] = {}
    for results in lists.values():
        for r in results:
            objs.setdefault(r.chunk_id, r)
    fused = rrf_fuse({k: [r.chunk_id for r in v] for k, v in lists.items()}, k=p.k, weights=ctx.weights)
    clauses = _clause_hits(lists)
    protected = {cid for cid, entries in clauses.items() if any(_supported_clause(m) for m in entries)}
    kept = _keep_protected(fused, protected, ctx.top_k) if p.preserve_clause_hits else fused[:ctx.top_k]
    included = {f["chunk_id"] for f in kept}
    ctx.note.update({"fused": kept, "candidate_count": len(fused),
                     "excluded": [{"chunk_id": f["chunk_id"], "rank": f["final_rank"],
                                   "reason": f"beyond_fusion_top_k({ctx.top_k})"}
                                  for f in fused if f["chunk_id"] not in included]})
    return [objs[f["chunk_id"]].model_copy(update={
        "score": f["rrf_score"], "rank": i, "retrieval_method": "hybrid_rrf",
        "details": {**objs[f["chunk_id"]].details, "ranks": f["ranks"], "fusion_rank": f["final_rank"],
                    "clause_hits": clauses.get(f["chunk_id"], []),
                    "contributions": {k: round(v, 5) for k, v in f["contributions"].items()}}})
        for i, f in enumerate(kept, start=1)]


# 점수 정규화 방법 → 함수. none 은 점수를 그대로 쓴다
_NORMALIZERS = {"minmax": minmax, "zscore": zscore, "none": list}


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
        norm = _NORMALIZERS[p.normalize](scores)
        w = ctx.weights.get(label, 1.0)
        for r, s in zip(results, norm):
            objs.setdefault(r.chunk_id, r)
            total[r.chunk_id] = total.get(r.chunk_id, 0.0) + w * s
            parts.setdefault(r.chunk_id, {})[label] = round(w * s, 5)
    order = sorted(total, key=lambda c: (-total[c], c))[:ctx.top_k]
    return [objs[c].model_copy(update={"score": total[c], "rank": i, "retrieval_method": "hybrid_weighted",
                                       "details": {"contributions": parts[c]}})
            for i, c in enumerate(order, start=1)]
