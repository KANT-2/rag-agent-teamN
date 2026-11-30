"""Fuse independent retriever votes for a physical page before choosing its representative child."""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.fusion.rrf import rrf_fuse
from app.operators import operator
from app.schemas.models import SearchResult


class PageRRFParams(BaseModel):
    k: int = Field(60, ge=1, le=1000, title="RRF k")


def _page_key(hit, idx):
    parent = idx.by_id.get(hit.parent_id)
    if (parent is not None and len(parent.pdf_pages) == 1 and parent.pdf_pages == hit.pdf_pages
            and parent.document_id == hit.document_id and parent.source_file == hit.source_file):
        return parent.chunk_id
    return hit.chunk_id


@operator("fuse", "page_rrf", "물리 페이지별 순위 결합", PageRRFParams,
          "한 검색기에서 같은 쪽은 한 번만 세고, 검색기별 페이지 순위를 RRF로 합친 뒤 대표 청크를 반환합니다.",
          cache="retrieval", trace_name="page_rrf_fusion")
def page_rrf(lists: dict[str, list[SearchResult]], p: PageRRFParams, ctx) -> list[SearchResult]:
    page_lists = {}
    representatives = {}
    priorities = {}
    for method, hits in lists.items():
        ordered = {}
        for original_rank, hit in enumerate(hits, 1):
            key = _page_key(hit, ctx.idx)
            if key in ordered:
                continue
            ordered[key] = None
            contribution = ctx.weights.get(method, 1.0) / (p.k + len(ordered))
            priority = (-contribution, original_rank, hit.chunk_id)
            if key not in priorities or priority < priorities[key]:
                priorities[key] = priority
                representatives[key] = hit
        page_lists[method] = list(ordered)

    fused = rrf_fuse(page_lists, k=p.k, weights=ctx.weights)
    output, kept, excluded = [], [], []
    for row in fused:
        key = row["chunk_id"]
        rep = representatives[key]
        rank = row["final_rank"]
        if rank > ctx.top_k:
            excluded.append({"chunk_id": rep.chunk_id, "page_key": key, "rank": rank,
                             "reason": f"beyond_fusion_top_k({ctx.top_k})"})
            continue
        kept.append({**row, "chunk_id": rep.chunk_id, "page_key": key})
        output.append(rep.model_copy(update={
            "rank": rank, "score": row["rrf_score"], "retrieval_method": "page_rrf",
            "details": {**rep.details, "page_key": key, "page_ranks": row["ranks"],
                        "contributions": row["contributions"], "fusion_rank": rank},
        }))
    ctx.note.update(fused=kept, candidate_count=len(fused), excluded=excluded)
    return output
