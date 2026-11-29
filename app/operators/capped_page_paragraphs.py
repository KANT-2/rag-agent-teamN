"""Fit source-aligned paragraphs from long parent pages into the usual context budget."""
from __future__ import annotations

import re

from pydantic import Field

from app.core.chunking.chunkers import approx_token_count, token_fixed_spans
from app.operators import operator
from app.operators.answer_ops import BudgetParams, budget
from app.operators.excerpt_context_ops import _record


class PageParagraphParams(BudgetParams):
    page_tokens: int = Field(240, ge=1, le=100000, title="쪽별 발췌 최대 토큰")
    keep_first: int = Field(2, ge=0, le=50, title="앞에서 원문을 유지할 페이지 수")


def _paragraph_spans(text, limit):
    """Yield maximal runs of whole paragraphs, or token windows inside an oversized one."""
    breaks = list(re.finditer(r"\n[ \t]*\n+", text))
    starts = [0, *(b.end() for b in breaks)]
    ends = [*(b.start() for b in breaks), len(text)]
    sizes = [approx_token_count(text[a:b]) for a, b in zip(starts, ends)]
    right = used = 0
    for left, size in enumerate(sizes):
        if size > limit:
            yield from token_fixed_spans(text, starts[left], ends[left], limit, limit // 2)
            right, used = left + 1, 0
            continue
        while right < len(sizes) and used + sizes[right] <= limit:
            used += sizes[right]
            right += 1
        if used:
            yield starts[left], ends[right - 1]
        used -= size


def _excerpt(hit, idx, limit):
    if (len(hit.pdf_pages) != 1 or hit.char_start is None or hit.table is not None
            or not hit.expanded_from or approx_token_count(hit.text) <= limit):
        return None
    for identifier in hit.expanded_from:
        child = idx.by_id.get(identifier)
        if (child is None or child.parent_id != hit.chunk_id or child.document_id != hit.document_id
                or child.source_file != hit.source_file
                or child.pdf_pages != hit.pdf_pages or child.char_start is None or not child.text.strip()):
            continue
        a = child.char_start - hit.char_start
        b = a + len(child.text)
        if a < 0 or hit.text[a:b] != child.text:
            continue

        def alignment(span):
            left, right = span
            return (max(0, min(b, right) - max(a, left)), -abs((a + b) - (left + right)), right - left)

        left, right = max(_paragraph_spans(hit.text, limit), key=alignment)
        return _record(hit, left, right)
    return None


@operator("context", "capped_page_paragraphs", "긴 페이지를 검색된 문단으로 줄이기", PageParagraphParams,
          "앞 순위 페이지는 보존하고, 뒤의 긴 페이지는 첫 일치 자식과 가장 많이 겹치는 연속 문단으로 줄인 뒤 문맥 예산을 적용합니다.")
def capped_page_paragraphs(hits, p: PageParagraphParams, ctx):
    candidates = []
    sources = {}
    for i, hit in enumerate(hits):
        excerpt = _excerpt(hit, ctx.idx, p.page_tokens) if i >= p.keep_first else None
        if excerpt:
            sources[excerpt.chunk_id] = hit.chunk_id
            hit = hit.model_copy(update={"chunk_id": excerpt.chunk_id, "text": excerpt.text,
                                         "char_start": excerpt.char_start, "char_end": excerpt.char_end})
        candidates.append(hit)
    records, excluded = budget(candidates, p, ctx)
    for record in records:
        if record.chunk_id in sources:
            record.citation_source_chunk_id = sources[record.chunk_id]
    return records, excluded
