"""Recover evidence at verified source boundaries after the normal context selection."""

from pydantic import Field

from app.core.chunking.chunkers import approx_token_count
from app.operators import operator
from app.operators.conditional_evidence_ops import (
    ConditionalEvidenceParams,
    _origin,
    conditional_evidence,
)
from app.operators.manual_evidence_ops import (
    TABLE_INTRO,
    _excerpt,
    _linked_section,
    _source_record,
    _table_after_intro,
    _table_parts,
    _tokens,
)


class ContiguousEvidenceParams(ConditionalEvidenceParams):
    join_selected: bool = Field(True, title="같은 쪽의 인접 근거 합치기")
    restore_neighbor: bool = Field(False, title="인접 원문 한 조각까지 복원")
    restore_reference: bool = Field(False, title="명시된 표·절차 참조 복원")
    boundary_chars: int = Field(400, ge=0, le=2000, title="경계 복원 추가 글자 수")


def _same_scope(a, b):
    return (
        a.document_id == b.document_id
        and a.source_file == b.source_file
        and len(a.pdf_pages) == 1
        and a.pdf_pages == b.pdf_pages
        and a.printed_pages == b.printed_pages
        and a.level == b.level
        and a.parent_id == b.parent_id
        and bool(a.section_path or a.section_title)
        and a.section_path == b.section_path
        and a.section_title == b.section_title
        and a.model_scope_basis == b.model_scope_basis
        and set(a.applicable_models) == set(b.applicable_models)
        and set(a.conditions) == set(b.conditions)
    )


def _source_bounds(record, unit, doc):
    """Align to the stored stream, widening a cut table cell to complete rows."""
    start, end = record.char_start, record.char_end
    if (
        start is None
        or end is None
        or not 0 <= unit.char_start <= start < end <= unit.char_end <= len(doc)
        or record.pdf_pages != unit.pdf_pages
        or record.source_file != unit.source_file
    ):
        return None
    original = doc[unit.char_start : unit.char_end]
    window = doc[start:end]
    if (
        original.strip() != unit.text
        or window.strip() != record.text
        or not record.text.strip()
    ):
        return None
    start += len(window) - len(window.lstrip())
    end = start + len(record.text)
    if unit.table and record.text != unit.text:
        offset = unit.char_start + len(original) - len(original.lstrip())
        rows, _ = _table_parts(unit.text, unit.table.header)
        intersect = [
            (offset + a, offset + b)
            for a, b in rows
            if offset + b > start and offset + a < end
        ]
        if not intersect:
            return None
        start, end = intersect[0][0], intersect[-1][1]
    return start, end


def _joined(a, ar, b, br, idx):
    # Callers consider only adjacent leaves. Never bridge an omitted non-whitespace span.
    if not _same_scope(a, b):
        return None
    if b.char_start < a.char_start:
        a, ar, b, br = b, br, a, ar
    doc = idx.docs.get(a.document_id)
    if (
        doc is None
        or a.char_end > b.char_start
        or doc[a.char_end : b.char_start].strip()
    ):
        return None
    left, right = _source_bounds(ar, a, doc), _source_bounds(br, b, doc)
    if left is None or right is None or right[1] - left[0] > 2000:
        return None
    start, end = left[0], right[1]
    boundaries = idx.page_boundaries.get(a.document_id, ())
    if boundaries and not any(
        page.pdf_page == a.pdf_pages[0] and page.start <= start < end <= page.end
        for page in boundaries
    ):
        return None
    text = doc[start:end]
    tables = [t for t in (ar.table, br.table, a.table, b.table) if t is not None]
    if (
        len({t.group_id for t in tables}) > 1
        or len({t.header for t in tables if t.header}) > 1
    ):
        return None
    table = max(tables, key=lambda t: len(t.header), default=None)
    if table and table.needs_header(text) and not (a.table and b.table):
        return None
    parent = idx.by_id.get(a.parent_id)
    source = (
        parent.chunk_id
        if (
            parent
            and parent.document_id == a.document_id
            and parent.char_start <= start < end <= parent.char_end
        )
        else None
    )
    return ar.model_copy(
        update={
            "chunk_id": f"{a.chunk_id}#through-{b.chunk_id}-{start}-{end}",
            "expanded_from": [a.chunk_id, b.chunk_id],
            "citation_source_chunk_id": source,
            "char_start": start,
            "char_end": end,
            "text": text,
            "table": table,
            "vector_row": None,
            "token_count": approx_token_count(table.passage(text) if table else text),
        }
    )


def _coalesce(records, idx, budget, trace):
    used = set()
    for _ in range(2):
        positions = {_origin(r): i for i, r in enumerate(records)}
        choices = []
        for i, record in enumerate(records):
            key = _origin(record)
            if (
                key in used
                or key not in idx.by_id
                or record.chunk_id != key
                and record.expanded_from
            ):
                continue
            for sibling in idx.page_neighbors(key):
                j = positions.get(sibling.chunk_id)
                if j is None or j <= i or sibling.chunk_id in used:
                    continue
                merged = _joined(idx.by_id[key], record, sibling, records[j], idx)
                if merged is None:
                    continue
                cost = max(
                    0,
                    len(merged.passage) - len(record.passage) - len(records[j].passage),
                )
                if cost <= budget:
                    choices.append((i, cost, j, merged))
        if not choices:
            break
        i, cost, j, merged = min(choices, key=lambda item: item[:3])
        used.update(merged.expanded_from)
        records[i] = merged
        records.pop(j)
        budget -= cost
        trace.append(
            {
                "kind": "joined_selected",
                "sources": merged.expanded_from,
                "added_chars": cost,
            }
        )
    return budget


def _restore(original, records, hits, p, ctx, budget, trace):
    if not budget or not (p.restore_reference or p.restore_neighbor):
        return
    idx = ctx.idx
    terms = _tokens(ctx.query.normalized) - set(ctx.query.detected_models)
    seen = {_origin(r) for r in original} | {
        c for r in records for c in r.expanded_from
    }
    positions = {_origin(r): i for i, r in enumerate(records)}
    ranks = {hit.chunk_id: i for i, hit in enumerate(hits, 1)}
    choices = []
    for i, record in enumerate(original):
        key = _origin(record)
        unit = idx.by_id.get(key)
        if unit is None or len(unit.pdf_pages) != 1:
            continue
        if p.restore_reference:
            table = (
                _table_after_intro(unit, idx)
                if TABLE_INTRO.search(record.text)
                else None
            )
            procedure = _linked_section(record, terms, ctx, seen)
            for kind, target in (
                ("table_reference", table),
                ("procedure_reference", procedure),
            ):
                if (
                    not target
                    or target.chunk_id in seen
                    or len(target.pdf_pages) != 1
                    or (
                        kind == "procedure_reference"
                        and not terms.intersection(_tokens(target.section_title))
                    )
                ):
                    continue
                excerpt = _excerpt(_source_record(target), terms, budget, budget, True)
                if excerpt:
                    choices.append(
                        (
                            (0, i, -len(terms.intersection(_tokens(excerpt.text)))),
                            None,
                            excerpt,
                            kind,
                            [key, target.chunk_id],
                            len(excerpt.passage),
                        )
                    )
        if not p.restore_neighbor or key not in positions:
            continue
        for target in idx.page_neighbors(key):
            if (
                target.chunk_id in seen
                or len(target.text.strip()) < 20
                or target.text.strip() == target.section_title
            ):
                continue
            merged = _joined(unit, record, target, _source_record(target), idx)
            if merged is None:
                continue
            cost = max(0, len(merged.passage) - len(record.passage))
            if cost > budget:
                continue
            matched = terms.intersection(_tokens(target.text))
            rank = ranks.get(target.chunk_id, len(hits) + 1)
            if not matched and rank > 15:
                continue
            novel = matched - _tokens(record.passage)
            choices.append(
                (
                    (1, -len(novel), i, rank, cost),
                    positions[key],
                    merged,
                    "restored_neighbor",
                    merged.expanded_from,
                    cost,
                )
            )
    if choices:
        _, pos, out, kind, sources, cost = min(choices, key=lambda item: item[0])
        if pos is None:
            records.append(out)
        else:
            records[pos] = out
        trace.append({"kind": kind, "sources": sources, "added_chars": cost})


@operator(
    "context",
    "contiguous_evidence",
    "인접 원문·참조 근거 복원",
    ContiguousEvidenceParams,
    "같은 페이지·절·모델 조건에서 이어지는 원문을 복원하고 표의 행과 출처를 추적합니다.",
)
def contiguous_evidence(hits, p, ctx):
    original, excluded = conditional_evidence(hits, p, ctx)
    records, trace = list(original), []
    budget = (
        _coalesce(records, ctx.idx, p.boundary_chars, trace)
        if p.join_selected
        else p.boundary_chars
    )
    _restore(original, records, hits, p, ctx, budget, trace)
    ctx.note["source_boundary_changes"] = trace
    used = {key for change in trace for key in change["sources"]}
    return records, [r for r in excluded if r.chunk_id not in used]
