"""Select a source-aligned row or procedure for an underrepresented part of a question."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from math import fsum, log1p
from typing import Literal

from pydantic import Field

from app.core.chunking.chunkers import approx_token_count
from app.operators import operator
from app.operators.contiguous_evidence_ops import (
    ContiguousEvidenceParams,
    contiguous_evidence,
)
from app.operators.manual_evidence_ops import (
    REFERENCE,
    _source_record,
    _spans,
    _table_parts,
    _tokens,
)
from app.operators.retrieve_ops import BM25Params, _bm25_queries, _content_tokens
from app.policies.brother_models import model_scope_header, model_scope_markers
from app.schemas.models import ExcludedChunk, TableReference


class ClauseEvidenceParams(ContiguousEvidenceParams):
    clause_chars: int = Field(
        380, ge=80, le=1200, title="조건별 원문 발췌 최대 글자 수"
    )
    placement: Literal["append", "replace", "adaptive"] = Field(
        "append", title="추가 또는 중복 근거 교체"
    )
    proposal_rank_limit: int = Field(
        50,
        ge=1,
        le=50,
        title="선택된 추가 근거의 허용 검색 순위",
        description="조건 충족도가 가장 높은 원문이 지정한 순위 밖이면 기존 문맥을 사용합니다.",
        exclude_if=lambda value: value == 50,
    )
    compare_table_rows: bool = Field(
        False,
        title="같은 표에서 비교 모델의 행 보완",
        description="두 모델을 비교할 때 같은 항목을 다룬 다른 모델의 원문 행을 한 개까지 추가합니다.",
        exclude_if=lambda value: not value,
    )


_QUERY = BM25Params(tokenizer="kiwi_v3", split_clauses=True, min_clause_tokens=2)
_GENERIC = {
    "제품",
    "설명서",
    "알려",
    "알",
    "방법",
    "무슨",
    "어떤",
    "정확",
    "경우",
    "하나",
    "하나요",
    "각각",
}
_AMOUNT = re.compile(
    r"몇|얼마|최[대소]|한도|상한|크기|속도|시간|번호|수치|계산|옵션|선택지|how many|limit",
    re.IGNORECASE,
)
_VALUE = re.compile(
    r"\d[\d,.]*(?:\s*(?:[%×x]\s*\d*|mm|cm|gsm|dpi|bps|ipm|ppm|mb|gb|kg|초|분|시간|매|건|자|쪽|개))"
    r"|\[[^]\n]{1,32}\]",
    re.IGNORECASE,
)
_ACTION = re.compile(
    r"어떻게|무엇으로|어떤|방법|절차|조치|조건|준비|설정|누르|수정|how|steps?",
    re.IGNORECASE,
)
_INSTRUCTION = re.compile(
    r"(?:십시오|합니다|누릅니다|확인|선택|분리|연결|사용)\b|\b(?:press|select|remove|check)\b",
    re.IGNORECASE,
)
_PARAGRAPH = re.compile(r"(?m)\n[ \t]*\n+|(?=^\s*(?:[•●]|\d{1,3}[.)])\s+)")
_ROW_BREAK = re.compile(r"\n[ \t]*\n+")
_FOOTNOTE = re.compile(r"(?<=[^\d\s])\s+\d{1,2}(?=\s*(?:,|$))")
_WORDS = re.compile(r"[^\W\d_]{2,}")


@dataclass(frozen=True)
class Clause:
    terms: frozenset[str]
    model: str | None
    numbers: bool
    action: bool


def _clauses(query):
    parts = _bm25_queries(query.normalized, _QUERY, query.model_filter)
    result = []
    for _, text, words in parts[1:] or parts:
        terms = frozenset(_content_tokens(words) - _GENERIC)
        if len(terms) < 2:
            continue
        declared = [m for m in query.detected_models if m in words]
        for model in declared or query.model_filter or [None]:
            clause = Clause(
                terms, model, bool(_AMOUNT.search(text)), bool(_ACTION.search(text))
            )
            if clause not in result:
                result.append(clause)
    return result


def _scoped_table_rows(text, table, width):
    if not table or " | " not in table.header:
        return []
    labels = {field.strip() for field in table.header.split(" | ")}
    rows = []
    for a, b in _spans(text, [m.end() for m in _ROW_BREAK.finditer(text)]):
        row = text[a:b]
        if row == table.header:
            continue
        cells = row.split(" | ")
        keys = [cell.partition(": ")[0].split(" (")[0] for cell in cells[1:]]
        if (
            not keys
            or any(": " not in cell for cell in cells[1:])
            or not set(keys) <= labels
        ):
            # A blank line inside a cell is ambiguous. Keep the entire table intact.
            return []
        qualifier = re.search(r"\(([^()]*)\)\s*$", cells[0])
        models = model_scope_header(qualifier[1] if qualifier else cells[0])
        if models and len(table.passage(row)) <= width:
            rows.append((a, b, frozenset(models)))
    return rows


@lru_cache(maxsize=4096)
def _windows(text, table, width, scoped_rows=False):
    if scoped_rows:
        return _scoped_table_rows(text, table, width), table
    if table:
        spans, caption = _table_parts(text, table.header)
        if caption != table.header:
            table = TableReference(group_id=table.group_id, header=caption)
    else:
        spans = _spans(text, [m.end() for m in _PARAGRAPH.finditer(text)])

    def fits(a, b):
        value = text[a:b]
        return len(table.passage(value) if table else value) <= width

    markers = model_scope_markers(text)
    row_starts = {a for a, _ in spans}
    result = []
    for i, (start, end) in enumerate(spans):
        preceding = [(offset, models) for offset, models in markers if offset <= start]
        models = frozenset()
        if preceding:
            # Keep a qualifying local model heading together with its evidence.
            start, models = preceding[-1]
            if table and start not in row_starts:
                continue
        next_scope = next((pos for pos, _ in markers if pos > start), len(text))
        if end > next_scope or not fits(start, end):
            continue
        for _, finish in spans[i + 1 :]:
            if finish > next_scope or not fits(start, finish):
                break
            end = finish
        if result and result[-1] == (start, end, models):
            continue
        result.append((start, end, models))
    return result, table


def _novel_source(record, records):
    a, b = record.char_start, record.char_end
    intervals = sorted(
        (max(a, r.char_start), min(b, r.char_end))
        for r in records
        if r.source_file == record.source_file
        and r.pdf_pages == record.pdf_pages
        and r.char_start is not None
        and r.char_end is not None
        and r.char_end > a
        and r.char_start < b
    )
    covered, last = 0, a
    for start, stop in intervals:
        covered += max(0, stop - max(start, last))
        last = max(last, stop)
    return covered <= (b - a) * 0.30 and all(
        record.text not in r.text
        for r in records
        if r.source_file == record.source_file
        and r.pdf_pages == record.pdf_pages
        and r.section_title == record.section_title
        and set(r.applicable_models) == set(record.applicable_models)
    )


def _pieces(hit, records, idx, width, scoped_rows=False):
    unit = idx.by_id.get(hit.chunk_id)
    if (
        not unit
        or len(unit.pdf_pages) != 1
        or not (unit.text == hit.text and unit.pdf_pages == hit.pdf_pages)
    ):
        return
    doc = idx.docs.get(unit.document_id, "")
    original = doc[unit.char_start : unit.char_end]
    if original.strip() != unit.text or not unit.text:
        return
    boundaries = idx.page_boundaries.get(unit.document_id, ())
    if boundaries and not any(
        page.pdf_page == unit.pdf_pages[0]
        and page.start <= unit.char_start < unit.char_end <= page.end
        for page in boundaries
    ):
        return
    offset = unit.char_start + len(original) - len(original.lstrip())
    windows, table = _windows(unit.text, unit.table, width, scoped_rows)
    record = _source_record(unit)
    for a, b, scope in windows:
        text = unit.text[a:b]
        if len(text) < 15 or text == unit.section_title:
            continue
        passage = table.passage(text) if table else text
        if len(passage) > width:
            continue
        piece = record.model_copy(
            update={
                "chunk_id": f"{unit.chunk_id}#clause-{a}-{b}",
                "citation_source_chunk_id": unit.chunk_id,
                "text": text,
                "table": table,
                "char_start": offset + a,
                "char_end": offset + b,
                "vector_row": None,
                "token_count": approx_token_count(passage),
            }
        )
        if scoped_rows:
            piece.applicable_models = [m for m in unit.applicable_models if m in scope]
            piece.model_scope_basis = "explicit"
        if _novel_source(piece, records):
            yield piece, scope


def _matched_categories(row, query):
    for cell in row.split(" | ")[1:]:
        label, sep, raw = cell.partition(": ")
        value = " ".join(_FOOTNOTE.sub("", raw).casefold().split())
        if not sep or any(ch.isdigit() for ch in value):
            continue
        words = {w for w in _WORDS.findall(value) if w in query}
        if words:
            yield (label, value), sum(map(len, words))


def _paired_table_row(hits, records, p, ctx):
    asked = set(ctx.query.detected_models)
    if len(asked) != 2:
        return None
    query = ctx.query.normalized.casefold()
    candidates = {}
    for rank, hit in enumerate(hits[: p.proposal_rank_limit], 1):
        local = [
            r
            for r in records
            if r.source_file == hit.source_file and r.pdf_pages == hit.pdf_pages
        ]
        if not hit.table or not local:
            continue
        by_category = defaultdict(list)
        for piece, scope in _pieces(hit, [], ctx.idx, p.clause_chars, scoped_rows=True):
            models = scope & asked & set(piece.applicable_models)
            if len(models) != 1:
                continue
            visible = any(
                r.char_start is not None
                and r.char_end is not None
                and r.char_start <= piece.char_start
                and piece.char_end <= r.char_end
                and piece.text in r.text
                for r in local
            )
            for category, strength in _matched_categories(piece.text, query):
                by_category[category].append((models, visible, piece, strength))
        for entries in by_category.values():
            seen = {m for models, visible, _, _ in entries if visible for m in models}
            if len(seen) != 1:
                continue
            for models, _, piece, strength in entries:
                if models & seen or not _novel_source(piece, records):
                    continue
                key = (
                    piece.source_file,
                    tuple(piece.pdf_pages),
                    piece.char_start,
                    piece.char_end,
                )
                previous = candidates.get(key)
                if previous is None or strength > previous[0]:
                    candidates[key] = strength, rank, piece
    best = max((entry[0] for entry in candidates.values()), default=0)
    winners = [entry for entry in candidates.values() if entry[0] == best]
    # Equal subject matches with different source rows can encode different conditions.
    return winners[0][1:] if len(winners) == 1 else None


@lru_cache(maxsize=16384)
def _values(text):
    return frozenset(m[0].casefold() for m in _VALUE.finditer(text))


def _support(clause, body, title, text, weights):
    shared = clause.terms & body
    if not shared:
        return 0.0
    total = fsum(weights[t] for t in sorted(clause.terms))
    covered = fsum(weights[t] for t in sorted(shared))
    headings = fsum(weights[t] for t in sorted((clause.terms & title) - shared))
    return (
        (covered + 0.4 * headings) / total
        + 0.10 * (clause.numbers and bool(_values(text)))
        + 0.06 * (clause.action and bool(_INSTRUCTION.search(text)))
    )


def _scores(clauses, record, weights, local_models=()):
    body, title = _tokens(record.passage), _tokens(record.section_title)
    return [
        0.0
        if c.model
        and (
            c.model not in record.applicable_models
            or local_models
            and c.model not in local_models
        )
        else _support(c, body, title, record.passage, weights)
        for c in clauses
    ]


def _pick(hits, records, clauses, ctx, width):
    terms = set().union(*(c.terms for c in clauses))
    frequency = Counter(
        t for hit in hits for t in terms.intersection(_tokens(hit.text))
    )
    weights = {t: 1 + log1p(len(hits) / (1 + frequency[t])) for t in terms}
    before = [_scores(clauses, r, weights) for r in records]
    best = [max(row[i] for row in before) for i in range(len(clauses))]
    values = [
        set().union(
            *(
                _values(r.passage)
                for r in records
                if not c.model or c.model in r.applicable_models
            )
        )
        for c in clauses
    ]
    links = {
        (r.source_file, m[1].strip())
        for r in records
        for m in REFERENCE.finditer(r.text)
    }
    winner, priority = None, None
    for rank, hit in enumerate(hits, 1):
        linked = (hit.source_file, hit.section_title) in links
        for piece, scope in _pieces(hit, records, ctx.idx, width):
            scores = _scores(clauses, piece, weights, scope)
            for i, (clause, score) in enumerate(zip(clauses, scores)):
                if score < 0.40:
                    continue
                new_value = clause.numbers and bool(_values(piece.passage) - values[i])
                gain = score - best[i]
                if gain < 0.06 and not (linked or new_value and gain >= -0.15):
                    continue
                merit = (
                    gain
                    + 0.16 * new_value
                    + 0.14 * linked
                    + 0.12 * score
                    + 0.10 / (1 + rank / 8)
                )
                order = (merit, -rank, -i, -piece.char_start)
                if priority is None or order > priority:
                    priority = order
                    winner = (piece, scores, before, i, rank)
    return winner


def _source_scope(record, idx):
    key = (
        record.expanded_from[0]
        if record.expanded_from
        else record.citation_source_chunk_id or record.chunk_id
    )
    unit = idx.by_id.get(key)
    if unit is not None:
        return (
            unit.document_id,
            tuple(record.pdf_pages),
            tuple(unit.section_path),
            unit.section_title,
            unit.parent_id,
            unit.model_scope_basis,
            frozenset(unit.applicable_models),
            frozenset(unit.conditions),
        )
    return None


def _replacement(records, before, scores, piece, targets, idx):
    # Protect the head, unique model coverage, and the best evidence for each clause.
    options = []
    for i in range(2, len(records)):
        r = records[i]
        peers = [other for j, other in enumerate(records) if j != i]
        if r.table or r.expanded_from or len(piece.passage) > len(r.passage):
            continue
        scope = _source_scope(r, idx)
        if scope is None or not any(
            _source_scope(other, idx) == scope for other in peers
        ):
            continue
        if any(
            m in r.applicable_models
            and not any(m in p.applicable_models for p in [*peers, piece])
            for m in targets
        ):
            continue
        if all(
            value <= max(scores[j], *(row[j] for n, row in enumerate(before) if n != i))
            for j, value in enumerate(before[i])
        ):
            options.append((max(before[i]), -i))
    return -min(options)[1] if options else None


@operator(
    "context",
    "clause_evidence",
    "질문 조건별 표 행·절차 발췌",
    ClauseEvidenceParams,
    "질문 조건을 나누고 검색 후보에서 부족한 조건을 담은 원문 행이나 절차 한 곳을 선택합니다.",
)
def clause_evidence(hits, p, ctx):
    records, excluded = _clause_context(hits, p, ctx)
    if p.compare_table_rows:
        pair = _paired_table_row(hits, records, p, ctx)
        if pair:
            rank, piece = pair
            ctx.note["comparison_table_row"] = {
                "rank": rank,
                "source": piece.citation_source_chunk_id,
                "excerpt": piece.chunk_id,
                "pdf_page": piece.pdf_pages[0],
                "characters": len(piece.passage),
            }
            return [*records, piece], [
                r for r in excluded if r.chunk_id != piece.citation_source_chunk_id
            ]
    return records, excluded


def _clause_context(hits, p, ctx):
    records, excluded = contiguous_evidence(hits, p, ctx)
    clauses = _clauses(ctx.query)
    if not records or not clauses:
        return records, excluded
    chosen = _pick(hits[:50], records, clauses, ctx, p.clause_chars)
    if chosen is None:
        return records, excluded
    piece, scores, before, clause, rank = chosen
    if rank > p.proposal_rank_limit:
        ctx.note["clause_skipped_rank"] = rank
        return records, excluded
    position = None
    if p.placement != "append":
        position = _replacement(
            records, before, scores, piece, ctx.query.detected_models, ctx.idx
        )
    if position is None and p.placement == "replace":
        return records, excluded
    out = list(records)
    if position is None:
        out.append(piece)
    else:
        out[position] = piece
    used = {r.citation_source_chunk_id or r.chunk_id for r in out}
    used.update(cid for r in out for cid in r.expanded_from)
    excluded = [r for r in excluded if r.chunk_id not in used]
    displaced = None
    if position is not None:
        old = records[position]
        displaced = old.citation_source_chunk_id or old.chunk_id
        if displaced not in used and not any(r.chunk_id == displaced for r in excluded):
            excluded.append(ExcludedChunk(chunk_id=displaced, reason="clause_coverage"))
    ctx.note["clause_evidence"] = {
        "terms": sorted(clauses[clause].terms),
        "model": clauses[clause].model,
        "rank": rank,
        "source": piece.citation_source_chunk_id,
        "excerpt": piece.chunk_id,
        "displaced": displaced,
        "pdf_page": piece.pdf_pages[0],
        "characters": len(piece.passage),
    }
    return out, excluded
