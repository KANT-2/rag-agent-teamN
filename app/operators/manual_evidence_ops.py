"""Select source-aligned manual rows and procedures, including one explicit section reference."""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache
from itertools import pairwise
from math import fsum, log1p

from pydantic import BaseModel, Field

from app.core.chunking.chunkers import approx_token_count
from app.operators import operator
from app.operators.retrieval_tokenizers import tokenize
from app.pipeline.page_boundaries import split_page_contexts
from app.schemas.models import ContextRecord, ExcludedChunk, TableReference


class ManualEvidenceParams(BaseModel):
    top_k: int = Field(6, ge=1, le=50, title="최대 발췌 수")
    max_chars: int = Field(3200, ge=100, le=100000, title="전체 근거 글자 수")
    page_chars: int = Field(1000, ge=100, le=20000, title="첫 발췌 목표 글자 수")
    preserve_rows: bool = Field(True, title="표 행과 머리글 함께 보존")
    follow_reference: bool = Field(True, title="원문에 명시된 절차 참조 한 번 따라가기")
    follow_table_intro: bool = Field(
        False,
        title="안내 문단이 가리키는 인접 표 사용",
        exclude_if=lambda value: not value,
    )


REFERENCE = re.compile(r"(?m)^\s*(?:참조\s*[·:]|[➤u]{1,2}\s*관련 정보\s*:)\s*([^\n]+)")
TABLE_INTRO = re.compile(
    r"(?<!\w)(?:이|아래|다음)\s*표(?:[의를에와]|\s)|\b(?:following|this) table\b",
    re.IGNORECASE,
)
STEP = re.compile(r"(?m)^(?=\d{1,3}[.)]\s)|\n[ \t]*\n")
CELL = re.compile(r"^([^|:\n]{1,50}):[ \t]+")
COLUMNS = re.compile(r"^열\s*\d+:[ \t]*(\S.*)$")


@lru_cache(maxsize=24576)
def _tokens(text: str) -> frozenset[str]:
    return frozenset(tokenize(text, "kiwi_v3"))


def _spans(text, starts):
    offsets = sorted({0, len(text), *starts})
    result = []
    for a, b in pairwise(offsets):
        value = text[a:b]
        body = value.strip()
        if body:
            a += len(value) - len(value.lstrip())
            result.append((a, a + len(body)))
    return result


@lru_cache(maxsize=4096)
def _table_parts(text, stored_header):
    first = text.split("\n", 1)[0]
    if first.lstrip().startswith("|"):
        # A Markdown separator is part of its header, never a data row.
        starts = [
            m.start()
            for m in re.finditer(r"(?m)^[ \t]*\|[^\n]+", text)
            if not re.fullmatch(r"[ |:\t-]+", m[0])
        ]
    elif match := CELL.match(first):
        starts = [
            m.start()
            for m in re.finditer(r"(?m)^" + re.escape(match[1]) + r":[ \t]+", text)
        ]
    else:
        starts = []
    rows = _spans(text, starts)
    header = stored_header
    if not header and len(rows) >= 2:
        # Numbered cells encode a native table without named keys. Copy the original
        # header only when the next row visibly changes from labels to a keyed value.
        first_row = text[slice(*rows[0])]
        labels = [COLUMNS.fullmatch(line) for line in first_row.splitlines()]
        following = text[slice(*rows[1])].splitlines()[0]
        first_value = following.partition(":")[2].strip()
        if (
            len(labels) >= 2
            and all(m and len(m[1]) <= 30 for m in labels)
            and not re.search(r"[\d\[\]]", labels[0][1])
            and re.match(r"(?:\d|\[)", first_value)
        ):
            header = first_row
    return rows, header


def _best_span(text, spans, terms, limit, header, whole_rows):
    """Choose a contiguous source slice. Context labels and character offsets stay valid."""
    if not spans:
        return None
    blocks = [text[a:b] for a, b in spans]
    vocab = [_tokens(block) for block in blocks]
    frequencies = Counter(term for block in vocab for term in block & terms)
    weights = {t: log1p(len(spans) / count) for t, count in frequencies.items()}
    scores = [fsum(weights[t] for t in terms & block) for block in vocab]

    def fits(a, b):
        passage = text[a:b]
        return len(header.passage(passage) if header else passage) <= limit

    eligible = [i for i, (a, b) in enumerate(spans) if fits(a, b)]
    if not eligible:
        if whole_rows:
            return None
        best = max(range(len(spans)), key=scores.__getitem__)
        a, b = spans[best]
        # A very long prose paragraph can still supply a bounded sentence or line.
        lines = [
            (a + m.start(), a + m.end())
            for m in re.finditer(r"[^\n.!?]+(?:[.!?]+|$)", text[a:b])
        ]
        if len(lines) > 1 and any(fits(x, y) for x, y in lines):
            return _best_span(text, lines, terms, limit, header, False)
        return a, min(b, a + limit)
    best = max(eligible, key=scores.__getitem__)
    left = right = best
    while True:
        candidates = []
        if left and fits(spans[left - 1][0], spans[right][1]):
            candidates.append((scores[left - 1], left - 1, right))
        if right + 1 < len(spans) and fits(spans[left][0], spans[right + 1][1]):
            candidates.append((scores[right + 1], left, right + 1))
        if not candidates:
            return spans[left][0], spans[right][1]
        _, left, right = max(candidates, key=lambda item: item[0])


def _source_record(hit):
    return ContextRecord(
        chunk_id=hit.chunk_id,
        source_file=hit.source_file,
        pdf_pages=hit.pdf_pages,
        printed_pages=hit.printed_pages,
        section_title=hit.section_title,
        applicable_models=hit.applicable_models,
        text=hit.text,
        table=hit.table,
        token_count=0,
        char_start=hit.char_start,
        char_end=hit.char_end,
        model_scope_basis=hit.model_scope_basis,
        level=hit.level,
        vector_row=hit.vector_row,
        expanded_from=getattr(hit, "expanded_from", []),
    )


def _excerpt(record, terms, width, remaining, preserve):
    text, header = record.text, record.table if preserve else None
    if not text.strip():
        return None
    limit = min(width, remaining)
    if header:
        spans, caption = _table_parts(text, header.header)
        header = TableReference(group_id=header.group_id, header=caption)
    else:
        spans = _spans(text, [m.end() for m in STEP.finditer(text)])
    passage = header.passage(text) if header else text
    if len(passage) <= limit:
        bounds = 0, len(text)
    else:
        bounds = _best_span(text, spans, terms, limit, header, bool(header))
        if bounds is None and header and limit < remaining:
            bounds = _best_span(text, spans, terms, remaining, header, True)
    if bounds is None:
        return None
    a, b = bounds
    piece = text[a:b]
    rendered = header.passage(piece) if header else piece
    if not piece.strip() or len(rendered) > remaining:
        return None
    patch = {
        "text": piece,
        "table": header,
        "token_count": approx_token_count(rendered),
    }
    if (a, b) != (0, len(text)):
        patch.update(
            chunk_id=f"{record.chunk_id}#excerpt-{a}-{b}",
            citation_source_chunk_id=record.citation_source_chunk_id or record.chunk_id,
            char_start=record.char_start + a if record.char_start is not None else None,
            char_end=record.char_start + b if record.char_start is not None else None,
        )
    return record.model_copy(update=patch)


def _linked_section(record, terms, ctx, seen):
    refs = [m[1].strip() for m in REFERENCE.finditer(record.text)]
    ranked = sorted(
        dict.fromkeys(refs), key=lambda title: len(_tokens(title) & terms), reverse=True
    )
    for title in ranked:
        sections = ctx.idx.referenced_section(record.source_file, title)
        eligible = [
            u
            for u in sections
            if u.chunk_id not in seen
            and u.section_title != record.section_title
            and (
                not ctx.query.model_filter
                or set(u.applicable_models).intersection(ctx.query.model_filter)
            )
            and (
                not record.applicable_models
                or not u.applicable_models
                or set(u.applicable_models).intersection(record.applicable_models)
            )
            and u.text.strip() != u.section_title.strip()
        ]
        if eligible:
            return max(
                eligible,
                key=lambda u: (
                    "procedure" in u.content_types,
                    len(_tokens(u.text) & terms),
                    -u.chunk_index,
                ),
            )
    return None


def _table_after_intro(hit, idx):
    if hit.table or not TABLE_INTRO.search(hit.text):
        return None
    original = idx.by_id.get(hit.chunk_id)
    if original is None or len(original.pdf_pages) != 1:
        return None
    candidates = idx.referenced_section(original.source_file, original.section_title)
    following = min(
        (
            c
            for c in candidates
            if c.char_start >= original.char_end and c.chunk_id != original.chunk_id
        ),
        key=lambda c: c.char_start,
        default=None,
    )
    text = idx.docs.get(original.document_id)
    if (
        following is not None
        and following.table
        and text is not None
        and original.pdf_pages == following.pdf_pages
        and original.parent_id == following.parent_id
        and set(original.applicable_models) == set(following.applicable_models)
        and set(original.conditions) == set(following.conditions)
        and not text[original.char_end : following.char_start].strip()
    ):
        return following
    return None


@operator(
    "context",
    "manual_evidence",
    "표 행·절차·연결 근거 발췌",
    ManualEvidenceParams,
    "질문과 관련된 원문 구간을 선택하고 표의 행·머리글 및 동일 문서의 명시적 절차 참조를 보존합니다.",
)
def manual_evidence(hits, p, ctx):
    terms = _tokens(ctx.query.normalized)
    selected, excluded, links, table_sources = [], [], [], []
    seen = set()
    remaining = p.max_chars

    def append(hit):
        nonlocal remaining
        added = []
        for record in split_page_contexts([_source_record(hit)], ctx.idx):
            if len(selected) >= p.top_k or not remaining:
                break
            width = max(80, round(p.page_chars / (1 + 0.22 * len(selected))))
            excerpt = _excerpt(record, terms, width, remaining, p.preserve_rows)
            if excerpt:
                selected.append(excerpt)
                added.append(excerpt)
                remaining -= len(excerpt.passage)
        if added:
            seen.add(hit.chunk_id)
        return added

    for hit in hits:
        if hit.chunk_id in seen:
            continue
        if len(selected) >= p.top_k or not remaining:
            excluded.append(
                ExcludedChunk(chunk_id=hit.chunk_id, reason="excerpt_budget")
            )
            continue
        target_table = (
            _table_after_intro(hit, ctx.idx)
            if p.follow_table_intro and p.preserve_rows
            else None
        )
        added = (
            append(target_table)
            if target_table and target_table.chunk_id not in seen
            else []
        )
        if added:
            seen.add(hit.chunk_id)
            table_sources.append({"from": hit.chunk_id, "to": target_table.chunk_id})
        else:
            added = append(hit)
        if not added:
            excluded.append(
                ExcludedChunk(
                    chunk_id=hit.chunk_id, reason="no_complete_passage_in_budget"
                )
            )
        if p.follow_reference and not links and len(selected) < p.top_k:
            for record in added:
                target = _linked_section(record, terms, ctx, seen)
                if target and append(target):
                    links.append({"from": record.chunk_id, "to": target.chunk_id})
                    break
    ctx.note["followed_references"] = links
    if p.follow_table_intro:
        ctx.note["adjacent_tables"] = table_sources
    return selected, excluded
