"""Context Assembly: 검색 결과 → LLM 에 전달할 근거 목록.

처리 순서 (각 제외 사유를 기록한다)
1. 중복 제거: 같은 chunk_id, 또는 다른 청크에 본문이 통째로 포함된 경우 (overlap 청크)
2. top_k 개까지만 선택
3. 최대 토큰 예산(max_tokens) 초과 시 제외
4. 정렬: relevance(검색 순위) 또는 document(원문 순서: 파일, 오프셋)
"""
from __future__ import annotations

from typing import Literal

from app.core.chunking.chunkers import approx_token_count
from app.schemas.models import Chunk, ContextRecord, ExcludedChunk, SearchResult


def assemble_context(results: list[SearchResult], chunks: dict[str, Chunk], *, top_k: int, max_tokens: int,
                     order: Literal["relevance", "document"] = "relevance", dedupe: bool = True
                     ) -> tuple[list[ContextRecord], list[ExcludedChunk]]:
    selected: list[SearchResult] = []
    excluded: list[ExcludedChunk] = []
    used_tokens = 0
    for r in results:
        if dedupe:
            if any(s.chunk_id == r.chunk_id for s in selected):
                excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason="duplicate_id"))
                continue
            dup = next((s for s in selected if r.text in s.text or s.text in r.text), None)
            if dup is not None:
                excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason=f"text_contained_in:{dup.chunk_id}"))
                continue
        if len(selected) >= top_k:
            excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason=f"beyond_top_k({top_k})"))
            continue
        t = approx_token_count(r.text)
        if used_tokens + t > max_tokens:
            excluded.append(ExcludedChunk(chunk_id=r.chunk_id, reason=f"token_budget({used_tokens}+{t}>{max_tokens})"))
            continue
        used_tokens += t
        selected.append(r)

    if order == "document":
        selected.sort(key=lambda r: (r.source_file, chunks[r.chunk_id].char_start if r.chunk_id in chunks
                                     else (r.char_start or 0)))

    ctx = [ContextRecord(chunk_id=r.chunk_id, source_file=r.source_file, pdf_pages=r.pdf_pages or [r.pdf_page],
                         printed_pages=r.printed_pages, section_title=r.section_title,
                         applicable_models=r.applicable_models, text=r.text, token_count=approx_token_count(r.text),
                         vector_row=r.vector_row, char_start=r.char_start, char_end=r.char_end,
                         model_scope_basis=r.model_scope_basis, level=r.level, expanded_from=r.expanded_from)
           for r in selected]
    return ctx, excluded
