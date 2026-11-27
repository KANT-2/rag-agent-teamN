"""Keep source-aligned tables intact across the other operators in a chunk level."""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, replace
from itertools import groupby

from pydantic import BaseModel, Field

from app.core.chunking.chunkers import length_fn
from app.core.chunking.stream import DocStream, Segment, segment_scope
from app.core.parsing.structured import known_column_headers
from app.core.parsing.table_detection import overlapping_cells
from app.operators import operator
from app.operators.chunk_ops import ChunkContext, Span, Unit
from app.schemas.models import TableReference


class PreserveTablesParams(BaseModel):
    max_size: int = Field(0, ge=0, le=40000, title="표 청크의 최대 크기",
                          description="0이면 표 전체를 유지합니다. 양수이면 완전한 행 사이에서만 나눕니다. 한 행은 이 크기를 넘을 수 있습니다.")
    unit: Unit = Field("chars", title="크기 단위", description="tokens는 단어·기호 기준 근사치입니다.")


@dataclass
class Row:
    start: int
    end: int
    segment: Segment
    width: int = 0
    heading: str = ""


def _cells(line: str) -> list[str]:
    line = line.strip().strip("|")
    cells = re.split(r"(?<!\\)\|", line)
    return [c.strip() for c in cells] if len(cells) > 1 else []


def _heading(first: str, second: str) -> str:
    cells, rules = _cells(first), _cells(second)
    if cells and len(cells) == len(rules) and all(re.fullmatch(r":?-{3,}:?", c) for c in rules):
        return " | ".join(cells)
    return ""


def _markdown_rows(text: str, seg: Segment):
    """An untyped pipe in prose is only a table under an actual Markdown divider."""
    lines = text[seg.start:seg.end].splitlines(keepends=True)
    i, pos, fence = 0, seg.start, ""
    while i < len(lines):
        line = lines[i]
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            mark = marker[1]
            if not fence:
                fence = mark
            elif mark.startswith(fence):
                fence = ""
        heading = _heading(line, lines[i + 1]) if not fence and i + 1 < len(lines) else ""
        if not heading:
            pos += len(line)
            i += 1
            continue
        width = len(_cells(line))
        end = pos + len(line) + len(lines[i + 1])
        yield Row(pos, end, seg, width, heading)
        pos, i = end, i + 2
        while i < len(lines) and len(_cells(lines[i])) == width:
            if i + 1 < len(lines) and _heading(lines[i], lines[i + 1]):
                break
            end = pos + len(lines[i])
            yield Row(pos, end, seg, width)
            pos, i = end, i + 1


def _rows(stream: DocStream, invalid):
    ids = {(s.pdf_page, s.group_id) for s in stream.segments if s.kind == "table_row" and s.group_id}
    for seg in stream.segments:
        if (seg.pdf_page, seg.group_id) in invalid:
            continue
        if seg.kind == "table_row" or (seg.kind == "figure" and (seg.pdf_page, seg.group_id) in ids):
            lines = stream.text[seg.start:seg.end].strip().splitlines()
            if not lines:
                continue
            line = lines[1] if seg.conditions and len(lines) > 1 else lines[0]
            heading = _heading(lines[-2], lines[-1]) if len(lines) >= 2 else ""
            yield Row(seg.start, seg.end, seg, len(_cells(line)), heading)
        elif "|" in stream.text[seg.start:seg.end]:
            yield from _markdown_rows(stream.text, seg)


def _grid_metadata(stream: DocStream):
    headers, invalid = {}, set()
    for page in stream.source_pages.values():
        for index, table in enumerate(page.tables):
            names = table.headers or (table.rows[0] if table.rows else [])
            if table.header_external or table.detection == "paired_rules" or known_column_headers(names):
                headers[page.pdf_page, f"table-{page.pdf_page}-{index}"] = " | ".join(str(v or "") for v in names)
        # Optional coordinate-based imports explicitly identify headerless grids too.
        structure = (page.import_metadata or {}).get("pdf_structure")
        if not isinstance(structure, dict):
            continue
        for grid in structure.get("tables") or []:
            if not isinstance(grid, dict) or not isinstance(grid.get("column_headers"), dict):
                continue
            names = grid["column_headers"]
            columns = sorted((int(k), v) for k, v in names.items() if str(k).isdigit() and isinstance(v, str))
            key = (page.pdf_page, grid.get("id"))
            headers[key] = " | ".join(v for _, v in columns)
            cells = [cell for row in grid.get("rows", []) if isinstance(row, dict)
                     for cell in row.get("cells", []) if isinstance(cell, dict)]
            # Old coordinate imports may contain overlapping drawings labelled e.g. "1".
            labels = {str(cell.get("text", "")).strip() for cell in cells}
            if len(labels) == 1 and next(iter(labels)).isdigit() and overlapping_cells(
                    c["bbox"] for c in cells if isinstance(c.get("bbox"), (list, tuple)) and len(c["bbox"]) == 4):
                invalid.add(key)
    return headers, invalid


def _tables(stream: DocStream):
    """Resolve table identity before splitting on model/condition boundaries."""
    headers, invalid = _grid_metadata(stream)
    group = None
    rows = []

    def finish():
        first = rows[0]
        ident = group or f"table-{first.segment.pdf_page}-at-{first.start}"
        header = headers.get((first.segment.pdf_page, group), first.heading)
        ref = TableReference(group_id=ident, header=header)
        for _, scoped in groupby(rows, key=lambda r: segment_scope(r.segment)):
            yield list(scoped), ref

    for row in _rows(stream, invalid):
        next_group = row.segment.group_id if row.segment.kind in ("table_row", "figure") else None
        if rows:
            previous = rows[-1]
            same_group = group and group == next_group
            linked_markdown = (previous.width and previous.width == row.width and
                               (rows[0].heading or not group and not next_group))
            if (previous.segment.pdf_page != row.segment.pdf_page
                    or stream.text[previous.end:row.start].strip()
                    or (row.heading and not same_group)
                    or (group and next_group and group != next_group)
                    or not (same_group or linked_markdown)):
                yield from finish()
                rows, group = [], None
        rows.append(row)
        group = group or next_group
    if rows:
        yield from finish()


def _covered(spans):
    intervals = []
    for sp in sorted(spans, key=lambda sp: sp.start):
        if intervals and sp.start <= intervals[-1][1]:
            intervals[-1] = intervals[-1][0], max(intervals[-1][1], sp.end)
        else:
            intervals.append((sp.start, sp.end))
    return intervals


def _parts(text, rows, ref, start, end, parent, params):
    length = length_fn(text, params.unit)
    head_size = length_fn(ref.header + "\n", params.unit)(0, len(ref.header) + 1) if ref.header else 0
    part = None
    for row in rows:
        a, b = max(row.start, start), min(row.end, end)
        if a >= b or not text[a:b].strip():
            continue
        if text[row.start:a].strip() or text[b:row.end].strip():
            raise ValueError(f"PDF {row.segment.pdf_page}쪽의 표 행이 부모 범위 또는 선택 범위 중간에서 잘렸습니다. "
                             "부모 계층에도 표 보존을 추가하거나 행 전체를 선택하세요.")
        if part is not None and params.max_size:
            cost = length(part.start, b)
            if ref.needs_header(text[part.start:b]):
                cost += head_size
            if cost > params.max_size:
                yield part
                part = None
        part = Span(a, b, parent, ref) if part is None else replace(part, end=b)
    if part is not None:
        yield part


@operator("chunk", "preserve_tables", "표 보존", PreserveTablesParams,
          "PDF 표 행과 Markdown 표를 한 청크로 묶습니다. 같은 쪽·부모·모델·조건 안에서 표를 보호하고 다른 분할·겹침은 본문에만 적용합니다.")
def preserve_tables(spans: list[Span], p: PreserveTablesParams, ctx: ChunkContext) -> list[Span]:
    tables = list(_tables(ctx.stream))
    if not tables:
        return spans
    ends = [rows[-1].end for rows, _ in tables]
    parents = defaultdict(list)
    for sp in spans:
        parents[sp.parent].append(sp)
    out = []
    for parent, source in parents.items():
        protected = []
        for start, end in _covered(source):
            i = bisect_right(ends, start)
            while i < len(tables) and tables[i][0][0].start < end:
                rows, ref = tables[i]
                protected.extend(_parts(ctx.text, rows, ref, start, end, parent, p))
                i += 1
        # Keep the original prose chunks, including deliberate overlaps or selection gaps.
        out.extend(protected)
        part_ends = [sp.end for sp in protected]
        for sp in source:
            cursor = sp.start
            i = bisect_right(part_ends, cursor)
            while i < len(protected) and protected[i].start < sp.end:
                part = protected[i]
                if cursor < part.start:
                    out.append(replace(sp, start=cursor, end=part.start))
                cursor = max(cursor, part.end)
                i += 1
            if cursor < sp.end:
                out.append(replace(sp, start=cursor))
    return sorted(out, key=lambda sp: (sp.start, sp.end))
