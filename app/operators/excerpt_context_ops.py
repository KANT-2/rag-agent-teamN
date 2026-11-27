"""Select bounded, contiguous passages from the children that retrieved each parent page."""
from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.core.chunking.chunkers import approx_token_count
from app.core.generation.prompts import CONTENT_MARKER, CONTEXT_SEPARATOR, build_messages
from app.operators import operator
from app.operators.answer_ops import CustomPromptParams
from app.pipeline.page_boundaries import split_page_contexts
from app.schemas.models import ContextRecord, ExcludedChunk


class ExcerptParams(BaseModel):
    top_k: int = Field(6, ge=1, le=50, title="최대 근거 수")
    max_chars: int = Field(3200, ge=100, le=100000, title="전체 근거 글자 수")
    page_chars: int = Field(1000, ge=100, le=20000, title="첫 근거의 최대 글자 수")


def _window(text, start, end, width, terms):
    if len(text) <= width:
        return 0, len(text)
    # Prefer an intact child. Long children are centred on a query-bearing line.
    anchor = (start + end) // 2
    if end - start > width:
        lines = list(re.finditer(r"[^\n]+", text[start:end]))
        if lines:
            best = max(lines, key=lambda line: sum(term in line[0].casefold() for term in terms))
            if any(term in best[0].casefold() for term in terms):
                anchor = start + (best.start() + best.end()) // 2
    left = min(max(0, anchor - width // 2), len(text) - width)
    right = left + width
    # Snap to nearby line ends without cutting the retrieved child out.
    if left and (br := text.find("\n", left, min(left + 100, start + 1))) != -1:
        left = br + 1
    if right < len(text) and (br := text.rfind("\n", max(end, right - 100), right)) != -1:
        right = br
    return left, right


@operator("context", "ranked_excerpts", "검색된 부분을 중심으로 근거 발췌", ExcerptParams,
          "검색된 자식 청크의 앞뒤 원문을 제한된 글자 수 안에서 여러 물리 페이지에 배분합니다.")
def ranked_excerpts(hits, p: ExcerptParams, ctx):
    records, excluded = [], []
    remaining = p.max_chars
    terms = {s.casefold() for s in re.findall(r"[\w-]{2,}", ctx.query.normalized)}
    for hit in hits:
        if len(records) >= p.top_k or remaining < 80:
            excluded.append(ExcludedChunk(chunk_id=hit.chunk_id, reason="excerpt_budget"))
            continue
        if not hit.text.strip():
            continue
        rank = len(records)
        width = min(remaining, max(80, round(p.page_chars / (1 + .22 * rank))))
        # expanded_from is ordered by original child rank. Use only validated offsets.
        start, end = 0, min(width, len(hit.text))
        for child_id in hit.expanded_from:
            child = ctx.idx.by_id.get(child_id)
            if child is None or hit.char_start is None:
                continue
            offset = child.char_start - hit.char_start
            if offset >= 0 and hit.text[offset:offset + len(child.text)] == child.text:
                start, end = offset, offset + len(child.text)
                break
        left, right = _window(hit.text, start, end, width, terms)
        part = hit.text[left:right]
        left += len(part) - len(part.lstrip())
        passage = part.strip()
        if not passage:
            continue
        a = hit.char_start + left if hit.char_start is not None else None
        b = a + len(passage) if a is not None else None
        clipped = passage != hit.text
        cid = f"{hit.chunk_id}#excerpt-{left}-{left+len(passage)}" if clipped else hit.chunk_id
        records.append(ContextRecord(chunk_id=cid, source_file=hit.source_file,
            pdf_pages=hit.pdf_pages or [hit.pdf_page], printed_pages=hit.printed_pages,
            section_title=hit.section_title, applicable_models=hit.applicable_models, text=passage,
            token_count=approx_token_count(passage), char_start=a, char_end=b,
            vector_row=hit.vector_row, model_scope_basis=hit.model_scope_basis, level=hit.level,
            expanded_from=hit.expanded_from, citation_source_chunk_id=hit.chunk_id if clipped else None))
        remaining -= len(passage)
    return split_page_contexts(records, ctx.idx), excluded


def format_compact_evidence(records):
    blocks, labels = [], {}
    for position, record in enumerate(records, 1):
        label = f"C{position}"
        labels[label] = record.chunk_id
        pages = ",".join(map(str, record.pdf_pages))
        title = f"{record.source_file} {pages}쪽 · {record.section_title}"
        if record.model_scope_basis == "explicit" and record.applicable_models:
            title += " · " + "/".join(record.applicable_models)
        blocks.append(f"[{label}] {title}\n{CONTENT_MARKER}{record.passage}")
    return CONTEXT_SEPARATOR.join(blocks), labels


@operator("prompt", "compact_evidence", "간결한 근거 라벨", CustomPromptParams,
          "출처·절 제목·본문에 명시된 모델 범위를 표시하고 문서 공통 모델 목록의 반복을 줄입니다.")
def compact_evidence(question, records, p: CustomPromptParams, ctx):
    return build_messages(question, records, system=p.system, mode=ctx.mode, target_models=ctx.query.detected_models,
                          user_template=p.user_template, context_formatter=format_compact_evidence)
