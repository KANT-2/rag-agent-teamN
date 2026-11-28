"""Context Assembly: 검색 결과 → LLM 에 전달할 근거 목록.

처리 순서 (각 제외 사유를 기록한다)
1. 중복 제거: 같은 chunk_id, 또는 다른 청크에 본문이 통째로 포함된 경우 (overlap 청크)
2. top_k 개까지만 선택
3. 최대 토큰 예산(max_tokens) 초과 시 제외
4. 정렬: relevance(검색 순위) 또는 document(원문 순서: 파일, 오프셋)
"""
from __future__ import annotations

from typing import Any, Literal

from app.core.chunking.chunkers import approx_token_count
from app.schemas.models import Chunk, ContextRecord, ExcludedChunk, SearchResult


def context_provenance(hit: Chunk | SearchResult) -> dict[str, Any]:
    """Location and model scope inherited by both whole passages and excerpts."""
    return {
        "source_file": hit.source_file,
        "printed_pages": hit.printed_pages,
        "section_title": hit.section_title,
        "applicable_models": hit.applicable_models,
        "model_scope_basis": hit.model_scope_basis,
        "level": hit.level,
        "vector_row": hit.vector_row,
        "expanded_from": getattr(hit, "expanded_from", []),
    }


def assemble_context(results: list[SearchResult], chunks: dict[str, Chunk], *, top_k: int, max_tokens: int,
                     order: Literal["relevance", "document"] = "relevance", dedupe: bool = True
                     ) -> tuple[list[ContextRecord], list[ExcludedChunk]]:
    selected: list[SearchResult] = []
    excluded: list[ExcludedChunk] = []
    used_tokens = 0

    def same_scope(a: SearchResult, b: SearchResult) -> bool:
        # Equal text in a different manual/model scope is not interchangeable evidence.
        return (a.source_file == b.source_file
                and set(a.applicable_models) == set(b.applicable_models)
                and a.model_scope_basis == b.model_scope_basis
                and a.section_path == b.section_path and a.section_title == b.section_title and a.table == b.table)

    for r in results:
        if not r.text.strip():
            excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason="empty_text"))
            continue
        t = approx_token_count(r.passage)
        if dedupe:
            if any(s.chunk_id == r.chunk_id for s in selected):
                excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason="duplicate_id"))
                continue
            dup = next((s for s in selected if same_scope(r, s) and r.text in s.text), None)
            if dup is not None:
                excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason=f"text_contained_in:{dup.chunk_id}"))
                continue
            # A later superset contains NEW evidence. Prefer it over its shorter selected
            # chunks if it fits, including when the count limit was already reached.
            contained = [i for i, s in enumerate(selected) if same_scope(r, s) and s.text in r.text]
            if contained:
                replacement_tokens = used_tokens - sum(approx_token_count(selected[i].passage) for i in contained) + t
                if replacement_tokens <= max_tokens:
                    for i in contained:
                        excluded.append(ExcludedChunk(chunk_id=selected[i].chunk_id,
                                                      reason=f"replaced_by_superset:{r.chunk_id}"))
                    at = contained[0]
                    selected = [s for i, s in enumerate(selected) if i not in contained]
                    selected.insert(at, r)
                    used_tokens = replacement_tokens
                    continue
        if len(selected) >= top_k:
            excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason=f"beyond_top_k({top_k})"))
            continue
        if used_tokens + t > max_tokens:
            excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason=f"token_budget({used_tokens}+{t}>{max_tokens})"))
            continue
        used_tokens += t
        selected.append(r)

    if order == "document":
        selected.sort(key=lambda r: (r.source_file, chunks[r.chunk_id].char_start if r.chunk_id in chunks
                                     else (r.char_start or 0)))

    ctx = [
        ContextRecord(**context_provenance(hit), chunk_id=hit.chunk_id, pdf_pages=hit.pdf_pages or [hit.pdf_page],
                      text=hit.text, table=hit.table, token_count=approx_token_count(hit.passage),
                      char_start=hit.char_start, char_end=hit.char_end)
        for hit in selected
    ]
    return ctx, excluded
