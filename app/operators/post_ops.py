"""후처리 연산자 (slot="post"). fn(hits, p, ctx) → hits. 위에서부터 차례로 적용.

확장(부모·섹션·이웃)은 결과의 단위를 바꾼다. 확장된 결과에는 expanded_from(원래 결과 청크들)을 남겨
'왜 이 큰 덩어리가 문맥에 들어갔는지'를 Trace 에서 따라갈 수 있다.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.config import stable_hash
from app.core.fusion.normalize import minmax
from app.operators import operator
from app.schemas.models import SearchResult

_TOK = re.compile(r"[A-Za-z0-9]+|[가-힣]+")


def _renumber(hits: list[SearchResult]) -> list[SearchResult]:
    return [h.model_copy(update={"rank": i}) for i, h in enumerate(hits, start=1)]


# ---------------------------------------------------------------------------
# 재정렬
# ---------------------------------------------------------------------------
class RerankParams(BaseModel):
    model: str = Field("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", title="재정렬 모델",
                       description="GPU 서버면 BAAI/bge-reranker-v2-m3")
    top_k: int | None = Field(None, ge=1, le=500, title="남길 개수", description="비우면 모두 남깁니다.")
    text: Literal["index", "body"] = Field("index", title="비교할 텍스트",
                                           description="index는 섹션 경로가 포함된 색인 텍스트를, body는 본문만 사용합니다.")


def _load_reranker(p: RerankParams, idx: Any) -> None:
    from app.core.reranking.cross_encoder import load_model

    load_model(p.model)


@operator("post", "rerank", "Cross-encoder 재정렬", RerankParams,
          "[질문, 청크] 쌍을 함께 모델에 넣어 관련도를 다시 매깁니다. 정확하지만 느립니다.",
          cache="reranking", trace_name="reranking", warmup=_load_reranker)
def rerank(hits: list[SearchResult], p: RerankParams, ctx) -> list[SearchResult]:
    from app.core.reranking.cross_encoder import rerank as cross_rerank

    if not hits:
        return []
    candidates = [(h.chunk_id, ctx.hit_text(h) if p.text == "index" else h.passage) for h in hits]
    rr = cross_rerank(ctx.query.normalized, candidates, p.model)
    orig = {h.chunk_id: h for h in hits}
    ctx.note["rerank"] = [x.model_dump() for x in rr]
    out = [orig[x.chunk_id].model_copy(update={
        "score": x.rerank_score, "rank": x.new_rank, "retrieval_method": "rerank",
        "details": {**orig[x.chunk_id].details, "original_rank": x.original_rank, "rank_change": x.rank_change,
                    "first_stage_score": orig[x.chunk_id].score}}) for x in rr]
    return out[:p.top_k] if p.top_k else out


class RerankFusionParams(RerankParams):
    rerank_weight: float = Field(0.4, ge=0, le=1, title="크로스 인코더 순위 비중")
    k: int = Field(10, ge=1, le=1000, title="RRF 순위 상수")
    first_stage_floor: float | None = Field(
        None, title="전달 개수를 정할 1차 점수 하한",
        description="하한 이상인 1차 후보 수로 전달 개수를 정합니다. 비우면 ‘남길 개수’만 적용합니다.",
    )
    min_results: int = Field(7, ge=1, le=500, title="점수 하한을 쓸 때 최소 개수")

    @model_validator(mode="after")
    def ordered_limits(self):
        if self.first_stage_floor is not None and self.top_k is not None and self.min_results > self.top_k:
            raise ValueError("최소 개수는 최대 개수 이하여야 합니다.")
        return self


def _fuse_rerank_scores(hits: list[SearchResult], p: RerankFusionParams, ctx) -> list[SearchResult]:
    ranked = []
    above_floor = 0
    for hit in hits:
        original_rank = hit.details["original_rank"]
        original_score = hit.details["first_stage_score"]
        score = (1 - p.rerank_weight) / (p.k + original_rank) + p.rerank_weight / (p.k + hit.rank)
        ranked.append((score, original_rank, hit))
        if p.first_stage_floor is not None and original_score >= p.first_stage_floor:
            above_floor += 1

    ranked.sort(key=lambda item: (-item[0], item[1], item[2].chunk_id))
    limit = p.top_k if p.top_k is not None else len(ranked)
    if p.first_stage_floor is not None:
        limit = min(limit, max(p.min_results, above_floor))
    ranked = ranked[:limit]
    ctx.note["rerank_fusion"] = {
        "candidates": len(hits), "returned": len(ranked),
        "above_first_stage_floor": above_floor if p.first_stage_floor is not None else None,
    }
    return [hit.model_copy(update={
        "rank": rank, "score": score, "retrieval_method": "rerank_rrf",
        "details": {**hit.details, "rank_change": original_rank - rank,
                    "cross_encoder_rank": hit.rank, "cross_encoder_score": hit.score},
    }) for rank, (score, original_rank, hit) in enumerate(ranked, 1)]


@operator("post", "rerank_rrf", "크로스 인코더와 1차 검색 순위 결합", RerankFusionParams,
          "앞 단계에서 받은 후보 전체를 크로스 인코더로 채점합니다. 두 순위를 가중 RRF로 결합한 뒤 전달 개수를 적용합니다.",
          cache="reranking", trace_name="reranking", warmup=_load_reranker)
def rerank_rrf(hits: list[SearchResult], p: RerankFusionParams, ctx) -> list[SearchResult]:
    scored = rerank(hits, p.model_copy(update={"top_k": None}), ctx)
    return _fuse_rerank_scores(scored, p, ctx)


# ---------------------------------------------------------------------------
# 확장
# ---------------------------------------------------------------------------
class ParentParams(BaseModel):
    level: str | None = Field(None, title="확장할 계층", description="비우면 바로 위 부모 계층",
                              json_schema_extra={"x-ref": "level"})


@operator("post", "expand_parent", "부모 청크로 확장", ParentParams,
          "작은 청크로 찾고, 그 청크가 속한 부모 청크(큰 덩어리)를 문맥으로 넘깁니다. 같은 부모는 한 번만 넣습니다.",
          result_level="parent")
def expand_parent(hits: list[SearchResult], p: ParentParams, ctx) -> list[SearchResult]:
    out: dict[str, SearchResult] = {}
    for h in hits:
        unit = ctx.idx.by_id.get(h.chunk_id)
        target = p.level or (ctx.idx.levels.get(unit.level) if unit else None)
        parent = ctx.idx.ancestor(unit, target) if unit and target else None
        if parent is None:
            out.setdefault(h.chunk_id, h)
            continue
        if parent.chunk_id in out:
            prev = out[parent.chunk_id]
            out[parent.chunk_id] = prev.model_copy(update={"expanded_from": [*prev.expanded_from, h.chunk_id]})
            continue
        out[parent.chunk_id] = ctx.result(parent.chunk_id, h.score, h.rank, "expand_parent",
                                          {"child_rank": h.rank, "child": h.chunk_id}, expanded_from=[h.chunk_id])
    return _renumber(list(out.values()))


def _span_result(ctx, base: SearchResult, doc_id: str, start: int, end: int, units: list, uid: str, method: str,
                 expanded_from: list[str], max_chars: int) -> SearchResult:
    text = ctx.idx.span_text(doc_id, start, end)
    document_text = getattr(ctx.idx, "docs", {}).get(doc_id)
    if document_text is not None:
        source_span = document_text[start:end]
        if source_span.strip() == text:
            start += len(source_span) - len(source_span.lstrip())
            end = start + len(text)
    truncated = bool(max_chars and len(text) > max_chars)
    if truncated:
        text = text[:max_chars] + "…"
        end = start + max_chars
    pages = sorted({pg for u in units for pg in u.pdf_pages})
    printed = list(dict.fromkeys(pp for u in units for pp in u.printed_pages))
    return base.model_copy(update={
        "chunk_id": uid, "text": text, "pdf_pages": pages, "pdf_page": pages[0] if pages else base.pdf_page,
        "printed_pages": printed, "char_start": start, "char_end": end, "vector_row": None, "retrieval_method": method,
        "expanded_from": expanded_from, "parent_id": None,
        "details": {**base.details, "units": [u.chunk_id for u in units],
                    **({"source_text_truncated": True} if truncated else {})}})


class SectionExpandParams(BaseModel):
    depth: int = Field(0, ge=0, le=6, title="섹션 깊이",
                       description="0이면 결과가 속한 가장 깊은 섹션으로 확장합니다. 1부터는 목차의 위에서부터 깊이를 셉니다.")
    max_chars: int = Field(8000, ge=0, le=100000, title="최대 글자 수", description="0이면 자르지 않습니다.")


@operator("post", "expand_section", "섹션 전체로 확장", SectionExpandParams,
          "결과가 속한 목차 섹션 전체를 문맥으로 넘깁니다. 같은 섹션은 한 번만 넣습니다.", result_level="mixed")
def expand_section(hits: list[SearchResult], p: SectionExpandParams, ctx) -> list[SearchResult]:
    out: dict[str, SearchResult] = {}
    for h in hits:
        unit = ctx.idx.by_id.get(h.chunk_id)
        if unit is None:
            out.setdefault(h.chunk_id, h)
            continue
        key = tuple(unit.section_path[:p.depth] if p.depth else unit.section_path)
        uid = f"{unit.document_id}#sec-{stable_hash([unit.document_id, key], 8)}"
        if uid in out:
            prev = out[uid]
            out[uid] = prev.model_copy(update={"expanded_from": [*prev.expanded_from, h.chunk_id]})
            continue
        members = [u for u in ctx.idx.level_units(unit.level) if u.document_id == unit.document_id
                   and tuple(u.section_path[:len(key)]) == key]
        start, end = min(u.char_start for u in members), max(u.char_end for u in members)
        out[uid] = _span_result(ctx, h, unit.document_id, start, end, members, uid, "expand_section", [h.chunk_id],
                                p.max_chars).model_copy(update={"section_title": key[-1] if key else h.section_title,
                                                                 "section_path": list(key)})
    return _renumber(list(out.values()))


class NeighborParams(BaseModel):
    window: int = Field(1, ge=1, le=10, title="앞뒤 청크 수")
    same_section: bool = Field(True, title="같은 섹션 안에서만")
    max_chars: int = Field(0, ge=0, le=100000, title="최대 글자 수", description="0이면 자르지 않습니다.")


@operator("post", "expand_neighbors", "이웃 청크로 확장", NeighborParams,
          "결과 청크의 앞뒤 청크를 이어 붙여 넘깁니다. 겹치는 확장 구간은 하나로 합칩니다.", result_level="mixed")
def expand_neighbors(hits: list[SearchResult], p: NeighborParams, ctx) -> list[SearchResult]:
    out: list[SearchResult] = []
    spans: list[tuple[str, int, int]] = []  # (doc, start, end) — 겹치면 앞 결과에 합친다
    for h in hits:
        unit = ctx.idx.by_id.get(h.chunk_id)
        if unit is None:
            out.append(h)
            spans.append(("", -1, -1))
            continue
        siblings = [u for u in ctx.idx.level_units(unit.level) if u.document_id == unit.document_id]
        pos = next(i for i, u in enumerate(siblings) if u.chunk_id == unit.chunk_id)
        group = [u for u in siblings[max(0, pos - p.window): pos + p.window + 1]
                 if not p.same_section or u.section_path == unit.section_path]
        start, end = min(u.char_start for u in group), max(u.char_end for u in group)
        hit_i = next((i for i, (d, s, e) in enumerate(spans) if d == unit.document_id and s < end and start < e), None)
        if hit_i is not None:
            d, s, e = spans[hit_i]
            prev = out[hit_i]
            members = [u for u in siblings if min(s, start) <= u.char_start and u.char_end <= max(e, end)]
            spans[hit_i] = (d, min(s, start), max(e, end))
            out[hit_i] = _span_result(ctx, prev, d, min(s, start), max(e, end), members, prev.chunk_id,
                                      "expand_neighbors", [*prev.expanded_from, h.chunk_id], p.max_chars)
            continue
        uid = f"{unit.chunk_id}~{p.window}"
        out.append(_span_result(ctx, h, unit.document_id, start, end, group, uid, "expand_neighbors", [h.chunk_id],
                                p.max_chars))
        spans.append((unit.document_id, start, end))
    return _renumber(out)


# ---------------------------------------------------------------------------
# 정리
# ---------------------------------------------------------------------------
class MMRParams(BaseModel):
    lambda_: float = Field(0.7, ge=0, le=1, title="관련도 비중 λ", description="1이면 관련도만, 0이면 다양성만 고려합니다.")
    top_k: int | None = Field(None, ge=1, le=500, title="남길 개수", description="비우면 모두 (순서만 바꿈)")


@operator("post", "mmr", "다양성 재정렬 (MMR)", MMRParams,
          "이미 고른 결과와 내용이 많이 겹치는 결과를 뒤로 보냅니다 (단어 겹침 기준).")
def mmr(hits: list[SearchResult], p: MMRParams, ctx) -> list[SearchResult]:
    if not hits:
        return []
    toks = [set(_TOK.findall(h.text.lower())) for h in hits]
    rel = minmax([h.score for h in hits])
    left, chosen = list(range(len(hits))), []
    limit = p.top_k or len(hits)
    while left and len(chosen) < limit:
        def gain(i: int) -> float:
            sim = max((len(toks[i] & toks[j]) / (len(toks[i] | toks[j]) or 1) for j in chosen), default=0.0)
            return p.lambda_ * rel[i] - (1 - p.lambda_) * sim
        best = max(left, key=lambda i: (gain(i), -i))
        chosen.append(best)
        left.remove(best)
    return [hits[i].model_copy(update={"rank": n, "details": {
                **hits[i].details, "mmr_from_rank": hits[i].rank,
                "original_rank": hits[i].rank, "rank_change": hits[i].rank - n,
                "mmr_lambda": p.lambda_}})
            for n, i in enumerate(chosen, start=1)]


class ClauseCoverageParams(BaseModel):
    max_promotions: int = Field(3, ge=1, le=5, title="절별 후보 승격 상한")
    min_coverage: float = Field(0.5, ge=0.5, le=1, title="최소 내용 토큰 일치 비율")
    min_matches: int = Field(2, ge=2, le=10, title="최소 일치 내용 토큰")


@operator("post", "clause_coverage", "복합 질문의 절별 근거 후보 보존", ClauseCoverageParams,
          "절별 BM25 1위 중 충분한 내용 토큰이 맞는 후보만 제한적으로 앞에 둡니다. 나머지 순위와 전체 후보는 보존합니다.")
def clause_coverage(hits: list[SearchResult], p: ClauseCoverageParams, ctx) -> list[SearchResult]:
    promoted: dict[str, list[str]] = {}
    covered: set[str] = set()
    for h in hits:
        queries = [m["query"] for m in h.details.get("clause_hits", [])
                   if m.get("rank") == 1 and m.get("score", 0) > 0
                   and m.get("coverage", 0) >= p.min_coverage
                   and len(m.get("matched_tokens", [])) >= p.min_matches and m["query"] not in covered]
        if queries and len(promoted) < p.max_promotions:
            promoted[h.chunk_id] = list(dict.fromkeys(queries))
            covered.update(queries)
    ordered = [h for h in hits if h.chunk_id in promoted] + [h for h in hits if h.chunk_id not in promoted]
    ctx.note["coverage_promotions"] = [{"chunk_id": cid, "queries": queries} for cid, queries in promoted.items()]
    return [h.model_copy(update={"rank": rank, "details": {
                **h.details, "coverage_from_rank": h.rank, "rank_change": h.rank - rank,
                "covered_queries": promoted.get(h.chunk_id, [])}})
            for rank, h in enumerate(ordered, start=1)]


class LimitParams(BaseModel):
    top_k: int = Field(10, ge=1, le=500, title="남길 개수")


@operator("post", "limit", "상위 N개만 남기기", LimitParams, "순서대로 앞의 N개만 남깁니다.")
def limit(hits: list[SearchResult], p: LimitParams, ctx: Any) -> list[SearchResult]:
    return hits[:p.top_k]


class MinScoreParams(BaseModel):
    min_score: float = Field(0.0, title="최소 점수", description="이 점수보다 낮은 결과를 뺍니다 (점수 척도는 앞 단계에 따라 다름).")


@operator("post", "min_score", "점수 하한", MinScoreParams, "점수가 기준보다 낮은 결과를 뺍니다.")
def min_score(hits: list[SearchResult], p: MinScoreParams, ctx: Any) -> list[SearchResult]:
    return _renumber([h for h in hits if h.score >= p.min_score])
