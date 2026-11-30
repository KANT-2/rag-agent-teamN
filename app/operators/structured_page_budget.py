"""Allocate the context budget to physical pages before restoring appended PDF transcriptions."""
from __future__ import annotations

import re
from pydantic import Field

from app.core.chunking.chunkers import approx_token_count
from app.operators import operator
from app.operators.answer_ops import BudgetParams, budget
from app.operators.excerpt_context_ops import _record


class StructuredPageParams(BudgetParams):
    protect_appendix_match: bool = Field(False, title="첫 검색 청크가 뒤의 PDF 원문에 걸치면 전체 페이지 사용")


_APPENDIX = re.compile(r"(?m)^## 같은 페이지의 PDF 원문[ \t]*$")


def _original_page(hit, idx):
    original = idx.by_id.get(hit.chunk_id)
    return (hit.level == "page" and len(hit.pdf_pages) == 1 and hit.table is None and hit.char_start is not None
            and original is not None and original.text == hit.text and original.char_start == hit.char_start
            and original.source_file == hit.source_file and original.pdf_pages == hit.pdf_pages)


def _structured_part(hit, idx, protect_appendix):
    if not _original_page(hit, idx):
        return None
    marker = _APPENDIX.search(hit.text)
    if marker is None or not hit.text[marker.end():].strip():
        return None
    body = hit.text[:marker.start()].rstrip()
    prose = " ".join(line.strip() for line in body.splitlines() if not line.lstrip().startswith("#"))
    if len(prose.strip()) < 50 or len(body) < len(hit.text) / 2:
        return None
    if protect_appendix:
        child = idx.by_id.get(hit.expanded_from[0]) if hit.expanded_from else None
        if child is None or child.parent_id != hit.chunk_id or child.char_start is None:
            return None
        left = child.char_start - hit.char_start
        right = left + len(child.text)
        if left < 0 or right > len(body) or hit.text[left:right] != child.text:
            return None
    return _record(hit, 0, len(body))


@operator("context", "structured_page_budget", "정리 본문을 먼저 담고 PDF 원문 복원", StructuredPageParams,
          "같은 쪽의 전사본이 붙은 페이지는 정리 본문으로 먼저 예산을 배분하고, 남은 토큰에 들어가면 원래 페이지 전체를 복원합니다.")
def structured_page_budget(hits, p: StructuredPageParams, ctx):
    return _pack_page_parts(hits, p, ctx, lambda hit: _structured_part(hit, ctx.idx, p.protect_appendix_match))


def _pack_page_parts(hits, p, ctx, select_part):
    candidates = []
    originals = {}
    for hit in hits:
        excerpt = select_part(hit)
        if excerpt is not None:
            originals[excerpt.chunk_id] = hit
            hit = hit.model_copy(update={"chunk_id": excerpt.chunk_id, "text": excerpt.text,
                                         "char_start": excerpt.char_start, "char_end": excerpt.char_end})
        candidates.append(hit)
    records, excluded = budget(candidates, p, ctx)
    remaining = p.max_tokens - sum(record.token_count for record in records)
    positions = {record.chunk_id: i for i, record in enumerate(records)}
    for excerpt_id, hit in originals.items():
        position = positions.get(excerpt_id)
        if position is None:
            continue
        excerpt = records[position]
        difference = approx_token_count(hit.passage) - excerpt.token_count
        if difference <= remaining:
            full, _ = budget([hit], p, ctx)
            records[position] = full[0]
            remaining -= difference
        else:
            excerpt.citation_source_chunk_id = hit.chunk_id
    for item in excluded:
        if item.chunk_id in originals:
            item.chunk_id = originals[item.chunk_id].chunk_id
    return records, excluded
