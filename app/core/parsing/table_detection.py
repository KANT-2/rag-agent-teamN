"""High-precision PDF tables. Ambiguous regions stay in the ordinary page text."""
from __future__ import annotations

from collections import defaultdict
from statistics import median

import pymupdf

from app.core.parsing.pymupdf_parser import _md_table, table_extraction_lock
from app.core.parsing.structured import known_column_headers
from app.schemas.models import ParsingWarning, TableData


def overlapping_cells(boxes) -> bool:
    # One rectangle can recur for a vertically merged cell. Distinct physical
    # cells may share an edge, but cannot cover the same interior.
    rects = sorted(set(tuple(box) for box in boxes if box))
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if b[0] >= a[2] - 1:
                break
            if min(a[2], b[2]) - b[0] > 1 and min(a[3], b[3]) - max(a[1], b[1]) > 1:
                return True
    return False


def _glyphs(page, text_page):
    number = 0
    for block in page.get_text("rawdict", textpage=text_page, sort=True)["blocks"]:
        for line in block.get("lines", []):
            number += 1
            for span in line["spans"]:
                for char in span["chars"]:
                    x0, y0, x1, y1 = char["bbox"]
                    yield ((x0 + x1) / 2, (y0 + y1) / 2, number, char["c"])


def _inside(x, y, box):
    return box[0] <= x < box[2] and box[1] <= y < box[3]


def open_row_boxes(detected, paths, read_text, line_boxes):
    """A filled header and matching horizontal rules can define an open-sided grid."""
    area = pymupdf.Rect(detected.bbox)
    if detected.row_count != 1 or area.height > 28:
        return []
    columns = sorted((p["rect"] for p in paths if p.get("fill") is not None and len(p["items"]) == 1
                      and p["items"][0][0] == "re" and abs(p["rect"].y0 - area.y0) < 1
                      and abs(p["rect"].y1 - area.y1) < 1 and p["rect"].width > 25
                      and area.x0 - 2 < p["rect"].x0 < area.x1), key=lambda r: r.x0)
    if len(columns) < 2 or any(not 0 <= b.x0 - a.x1 <= 8 for a, b in zip(columns, columns[1:])):
        return []
    names = [read_text(r) for r in columns]
    if not (known_column_headers(names) or [s.strip().lower() for s in names] in
            (["옵션", "설명"], ["option", "description"])):
        return []
    rules = [p["rect"] for p in paths if p["type"] == "s" and p["rect"].height < .1]
    ends = set.intersection(*({round(r.y0, 1) for r in rules if r.y0 > area.y1
                               and abs(r.x0 - col.x0) < 1 and abs(r.x1 - col.x1) < 1} for col in columns))
    rows, top = [columns], columns[0].y1
    for end in sorted(ends):
        if any(top < (y0 + y1) / 2 < end and any(x0 < c.x1 - 2 and x1 > d.x0 + 2
               for c, d in zip(columns, columns[1:])) for x0, y0, x1, y1 in line_boxes):
            break
        row = [pymupdf.Rect(c.x0, top, c.x1, end) for c in columns]
        if not read_text(row[0]):
            break
        rows.append(row)
        top = end
    return rows if len(rows) > 1 else []


def _cell_text(glyphs, box):
    lines = defaultdict(list)
    for x, y, line, char in glyphs:
        if _inside(x, y, box):
            lines[line].append(char)
    return "\n".join("".join(chars).strip() for chars in lines.values()).strip()


def _ruled(table, glyphs, words, pictures):
    grid = table.rows
    boxes = {tuple(b) for row in grid for b in row.cells if b}
    edges = sorted({round(b[1], 2) for b in boxes})
    if len(edges) != len(grid) or not boxes or overlapping_cells(boxes):
        return None, "셀 내부가 겹치거나 행 경계를 확정할 수 없습니다."
    # A drawn separator inside a single PDF word would turn a title or a code
    # into two unrelated cell values.
    for x0, y0, x1, y1, *_ in words:
        y = (y0 + y1) / 2
        if _inside((x0 + x1) / 2, y, table.bbox) and any(
            b[1] <= y < b[3] and x0 + 1 < b[2] < x1 - 1 for b in boxes
        ):
            return None, "열 경계가 원문 단어를 가로지릅니다."
    by_cell = defaultdict(dict)
    for x, y, line, char in glyphs:
        if not _inside(x, y, table.bbox):
            continue
        cell = next((b for b in boxes if _inside(x, y, b)), None)
        if cell is not None:
            by_cell[cell].setdefault(line, []).append(char)
        elif char.strip():
            return None, "어느 셀에도 속하지 않는 원문 글자가 있습니다."
    values = {b: "\n".join("".join(chars).strip() for chars in lines.values()).strip()
              for b, lines in by_cell.items()}
    if not any(values.values()):
        return None, "읽을 수 있는 텍스트 셀이 없습니다."
    ends = [*edges[1:], table.bbox[3]]
    active, rows = {}, []
    for row, top, bottom in zip(grid, edges, ends, strict=True):
        middle = (top + bottom) / 2
        cells = []
        for column, box in enumerate(row.cells):
            if box:
                active[column] = tuple(box)
            physical = active.get(column)
            cells.append(values.get(physical, "") if physical and physical[1] <= middle < physical[3] else None)
        rows.append(cells)
    names = [str(v or "") for v in (table.header.names or [])]
    external = bool(table.header.external and known_column_headers(names))
    visual = _visual_cells([r.cells for r in grid], rows, pictures)
    return TableData(bbox=list(table.bbox), rows=rows, headers=names if external else [],
                     header_external=external, markdown=_md_table(rows), visual_cells=visual, detection="ruled"), ""


def _visual_cells(boxes, rows, pictures):
    return [dict(row=i, column=j, bbox=tuple(box)) for i, row in enumerate(boxes)
            for j, box in enumerate(row) if box and not rows[i][j]
            and any(p in (pymupdf.Rect(box) + (1, 1, -1, -1)) for p in pictures)]


def _text_lines(words):
    """Group words on the same visual baseline, then separate columns at wide gutters."""
    lines = []
    for word in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        y = (word[1] + word[3]) / 2
        if not lines or y - lines[-1][0] > min(3, (word[3] - word[1]) / 3):
            lines.append((y, []))
        lines[-1][1].append(word)
    for _, line in lines:
        cells = []
        gap = max(12, median(w[3] - w[1] for w in line) * 1.25)
        for w in sorted(line, key=lambda w: w[0]):
            rect = pymupdf.Rect(w[:4])
            if cells and rect.x0 - cells[-1][0].x1 < gap:
                cells[-1][0].include_rect(rect)
                cells[-1][1].append(w[4])
            else:
                cells.append((rect, [w[4]]))
        yield [(rect, " ".join(tokens)) for rect, tokens in cells]


def _aligned(words, ruled_boxes):
    lines = list(_text_lines(words))
    i = 0
    while i < len(lines):
        head = lines[i]
        names = [value for _, value in head]
        i += 1
        if len(head) < 2 or not known_column_headers(names):
            continue
        rows, area = [names], pymupdf.Rect(head[0][0]) | head[-1][0]
        height = median(rect.height for rect, _ in head)
        j = i
        while j < len(lines):
            line = lines[j]
            if (len(line) != len(head) or line[0][0].y0 - area.y1 > 1.6 * height
                    or any(abs(rect.x0 - anchor.x0) > max(4, height / 2)
                           for (rect, _), (anchor, _) in zip(line, head))
                    or known_column_headers([value for _, value in line])):
                break
            rows.append([value for _, value in line])
            for rect, _ in line:
                area.include_rect(rect)
            j += 1
        if len(rows) < 3 or any((area & box).get_area() for box in ruled_boxes):
            continue
        # An aligned but incomplete next line may be a wrapped cell. Leave
        # this region in the source until its row membership can be established.
        if j < len(lines):
            following = lines[j]
            if (following[0][0].y0 - area.y1 < height and len(following) < len(head)
                    and any(abs(following[0][0].x0 - anchor.x0) <= height / 2 for anchor, _ in head)):
                continue
        yield TableData(bbox=list(area), rows=rows, headers=names, markdown=_md_table(rows), detection="aligned_text")
        i = j


def detect_tables(page: pymupdf.Page) -> tuple[list[TableData], list[ParsingWarning]]:
    text_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
    words = page.get_text("words", textpage=text_page)
    glyphs = list(_glyphs(page, text_page))
    accepted, warnings, boxes = [], [], []
    with table_extraction_lock:
        paths = page.get_drawings()
        pictures = [p["rect"] for p in paths if p["rect"].width > 2 and p["rect"].height > 2]
        pictures.extend(pymupdf.Rect(img["bbox"]) for img in page.get_image_info())
        line_boxes = [line["bbox"] for block in page.get_text("dict", textpage=text_page)["blocks"]
                      for line in block.get("lines", [])]
        for table in page.find_tables(paths=paths, use_layout=False).tables:
            boxes.append(pymupdf.Rect(table.bbox))
            opened = open_row_boxes(table, paths, lambda b: _cell_text(glyphs, b), line_boxes)
            if opened:
                rows = [[_cell_text(glyphs, cell) for cell in row] for row in opened]
                area = opened[0][0] | opened[-1][-1]
                boxes[-1] = area
                accepted.append(TableData(bbox=list(area), rows=rows, headers=rows[0], markdown=_md_table(rows),
                    detection="paired_rules", visual_cells=_visual_cells(opened, rows, pictures)))
                continue
            result, reason = _ruled(table, glyphs, words, pictures)
            if result:
                accepted.append(result)
            else:
                warnings.append(ParsingWarning(code="table_geometry_unconfirmed",
                    message=f"표 후보 {tuple(round(n, 1) for n in table.bbox)}: {reason} 원문을 유지합니다."))
    accepted.extend(_aligned(words, boxes))
    return sorted(accepted, key=lambda t: (t.bbox[1], t.bbox[0])), warnings
