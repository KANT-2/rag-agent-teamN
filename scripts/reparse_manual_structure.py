"""Reconcile a reviewed page transcription with the original PDF text and physical table cells."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import pymupdf

from app.core.files import sha256_file
from app.core.parsing.models_detect import find_models
from app.core.parsing.pymupdf_parser import table_extraction_lock
from app.core.parsing.structured import known_column_headers, render_blocks
from app.operators.structured_parse_ops import ManualPages
from app.schemas.models import ContentBlock
from scripts.repair_pdf_transcription import MODEL_LIST, SYMBOLS, verified_fonts


def compact(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def checksum(text):
    return hashlib.sha256(text.encode()).hexdigest()


def box(rect):
    return [round(float(n), 2) for n in rect]


def union(rects):
    area = pymupdf.Rect(rects[0])
    for rect in rects[1:]:
        area |= pymupdf.Rect(rect)
    return box(area)


@dataclass
class Line:
    raw: str
    visible: str
    rect: list
    block: int


class PageSource:
    def __init__(self, page, fonts):
        self.page = page
        self.fonts = fonts
        self._chars = None
        self._textpage = None
        self._graphics = None
        self.lines = []
        self.ends = []
        parts = []
        offset = 0
        for index, block in enumerate(page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]):
            for line in block.get("lines", []):
                spans = line["spans"]
                raw = "".join(s["text"] for s in spans)
                visible = "".join(
                    "".join(SYMBOLS.get(c, c) for c in s["text"]) if s["font"] in fonts else s["text"]
                    for s in spans
                )
                normalized = compact(visible)
                if not normalized:
                    continue
                self.lines.append(Line(raw, visible, box(line["bbox"]), index))
                parts.append(normalized)
                offset += len(normalized)
                self.ends.append(offset)
        self.text = "".join(parts)
        self.has_encoded_glyphs = any(line.raw != line.visible for line in self.lines)

    def locate(self, text):
        plain = re.sub(r"^#{1,6}\s+|^[-•]\s+", "", text.strip())
        query = compact(plain)
        if len(query) < 5:
            return None
        start = self.text.find(query)
        if start < 0 or self.text.find(query, start + 1) >= 0:
            return None
        left, right = bisect_right(self.ends, start), bisect_right(self.ends, start + len(query) - 1)
        return union([line.rect for line in self.lines[left : right + 1]])

    def cell(self, text, rect):
        # The table extractor and glyph spans sometimes have different reading
        # orders. Decode only when the same cell contains the exact source text.
        if not self.has_encoded_glyphs:
            return text
        selected = [
            line
            for line in self.lines
            if rect[0] <= (line.rect[0] + line.rect[2]) / 2 < rect[2]
            and rect[1] <= (line.rect[1] + line.rect[3]) / 2 < rect[3]
        ]
        if not any(line.raw != line.visible for line in selected):
            return text
        original = "".join("".join(line.raw.split()) for line in selected)
        if original != "".join(text.split()):
            return text
        rendered = iter("".join("".join(line.visible.split()) for line in selected))
        return "".join(c if c.isspace() else next(rendered) for c in text)

    def centered_text(self, rect):
        if self._chars is None:
            self._chars = []
            for block in self.page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
                for line in block.get("lines", []):
                    chars = []
                    for span in line["spans"]:
                        for ch in span["chars"]:
                            x0, y0, x1, y1 = ch["bbox"]
                            raw = ch["c"]
                            visible = SYMBOLS.get(raw, raw) if span["font"] in self.fonts else raw
                            chars.append(((x0 + x1) / 2, (y0 + y1) / 2, raw, visible))
                    self._chars.append(chars)
        raw, rendered = [], []
        for line in self._chars:
            selected = [v for v in line if rect[0] <= v[0] < rect[2] and rect[1] <= v[1] < rect[3]]
            if selected:
                raw.append("".join(v[2] for v in selected))
                rendered.append("".join(v[3] for v in selected))
        return "\n".join(raw).strip(), "\n".join(rendered).strip()

    def read_cell(self, value, rect):
        if self._textpage is None:
            self._textpage = self.page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
        raw_box = self._textpage.extractTextbox(pymupdf.Rect(rect)).strip()
        grid = self.cell(value, rect)
        boxed = self.cell(raw_box, rect)
        if compact(grid) == compact(boxed) and (
            not self.has_encoded_glyphs or grid != value or not any(c in value for c in SYMBOLS)
        ):
            return {"text": grid}
        raw, visible = self.centered_text(rect)
        if compact(grid) == compact(boxed) and compact(raw) == compact(value) and raw == visible:
            return {"text": grid}
        if compact(visible) in (compact(grid), compact(boxed)) or compact(raw) in (
            compact(value),
            compact(raw_box),
        ):
            chosen = visible
            if compact(visible) == compact(grid):
                chosen = grid
            elif compact(visible) == compact(boxed):
                chosen = boxed
            if compact(chosen) == compact(grid) == compact(boxed):
                return {"text": chosen}
            return {"text": chosen, "reading": "glyph_centers", "grid_reading": grid, "box_reading": boxed}
        if compact(grid) == compact(boxed):
            return {"text": grid}
        return {
            "text": grid,
            "reading": "visual_review",
            "grid_reading": grid,
            "box_reading": boxed,
            "center_reading": visible,
        }

    def cell_graphics(self, bounds):
        if self._graphics is None:
            self._graphics = [("image", pymupdf.Rect(item["bbox"])) for item in self.page.get_image_info()]
            for path in self.page.get_drawings():
                if any(part[0] in {"c", "qu"} for part in path["items"]):
                    self._graphics.append(("vector", pymupdf.Rect(path["rect"])))
        area = pymupdf.Rect(bounds)
        kinds = {
            kind
            for kind, rect in self._graphics
            if rect.width > 1 and rect.height > 1 and (area & rect).get_area() >= 0.90 * rect.get_area()
        }
        if kinds:
            return sorted(kinds)
        # Print-quality samples can consist entirely of straight strokes.
        # Exclude the border and compare against the dominant interior color.
        inner = area + (2, 2, -2, -2)
        if inner.width < 2 or inner.height < 2:
            return []
        pix = self.page.get_pixmap(clip=inner, matrix=pymupdf.Matrix(1.1, 1.1), colorspace=pymupdf.csGRAY)
        if pix.width < 3 or pix.height < 3:
            return []
        colors = Counter()
        samples = pix.samples_mv
        for y in range(1, pix.height - 1):
            colors.update(samples[y * pix.stride + 1 : y * pix.stride + pix.width - 1])
        background = colors.most_common(1)[0][0]
        different = sum(count for color, count in colors.items() if abs(color - background) > 60)
        return ["printed_marks"] if different >= 7 else []

    def single_row_cuts_word(self, table):
        if len(table.rows) != 1:
            return False
        cells = [r for r in table.rows[0].cells if r]
        edges = [r[0] for r in cells[1:]]
        for x0, y0, x1, y1, *_ in self.page.get_text("words", flags=pymupdf.TEXTFLAGS_TEXT):
            if table.bbox[1] <= (y0 + y1) / 2 <= table.bbox[3] and any(x0 + 1 < x < x1 - 1 for x in edges):
                return True
        return False


TABLE = re.compile(r"^\s*\|.*\|\s*$")
RULE = re.compile(r"^[\s|:-]+$")
STEP = re.compile(r"^(?:[0-9]{1,2}|[a-zA-Z])[.)]\s+\S")
WARNING = re.compile(
    r"^(?:#{1,6}\s*)?(?:경고|주의|중요|WARNING|CAUTION|IMPORTANT)(?:\s|[:：]|$)", re.IGNORECASE
)
FIGURE = re.compile(
    r"^(?:\[(?:외형도 치수선|[^\]]*그림의 모델)\]|\[?(?:그림|도해)\s*(?:설명|캡션)?\s*[:：])"
)
HEADING = re.compile(r"^#{1,6}\s+\S")


def line_kind(line):
    if TABLE.match(line):
        return "table_row"
    if FIGURE.match(line):
        return "figure"
    if WARNING.match(line):
        return "warning"
    if HEADING.match(line):
        return "heading"
    if STEP.match(line):
        return "procedure"
    return "paragraph"


def reviewed_blocks(text):
    blocks = []
    lines = []
    current = None
    for line in text.splitlines():
        clean = line.strip()
        kind = line_kind(clean) if clean else None
        if lines and (kind != "paragraph" or current in {"heading", "table_row", "figure"}):
            blocks.append(ContentBlock(kind=current, text="\n".join(lines)))
            lines = []
        if clean:
            if not lines:
                current = kind
            lines.append(line)
    if lines:
        blocks.append(ContentBlock(kind=current, text="\n".join(lines)))
    grouped = []
    for block in blocks:
        prev = grouped[-1] if grouped else None
        if prev and block.kind == "table_row" and RULE.fullmatch(block.text) and prev.kind == "table_row":
            grouped[-1] = prev.model_copy(update={"text": prev.text + "\n" + block.text})
        elif (
            prev
            and prev.kind == "warning"
            and block.kind == "paragraph"
            and re.fullmatch(
                r"(?:#{1,6}\s*)?(?:경고|주의|중요|WARNING|CAUTION|IMPORTANT)\s*[:：]?",
                prev.text.strip(),
                re.IGNORECASE,
            )
        ):
            grouped[-1] = prev.model_copy(update={"text": prev.text + "\n\n" + block.text})
        else:
            grouped.append(block)
    if compact("".join(b.text for b in grouped)) != compact(text):
        raise ValueError("Transcription characters changed while identifying blocks")
    return grouped


def table_grid(table, source, group, *, reviewed_rows=(), visually_checked=False):
    physical_rows = table.rows
    values = table.extract()
    y_starts = sorted({round(c[1], 2) for row in physical_rows for c in row.cells if c})
    if len(y_starts) != len(physical_rows) or len(values) != len(physical_rows):
        return None
    edges = [*y_starts, round(table.bbox[3], 2)]
    rows, active = [], {}
    for i, (row, strings) in enumerate(zip(physical_rows, values)):
        cells, empty = [], []
        mid_y = (edges[i] + edges[i + 1]) / 2
        for col, (rect, value) in enumerate(zip(row.cells, strings)):
            if rect:
                cell = {
                    "column": col,
                    "bbox": box(rect),
                    **source.read_cell(str(value or "").strip(), rect),
                    "origin_row": i,
                }
                if not cell["text"]:
                    cell["graphic_candidates"] = source.cell_graphics(rect)
                active[col] = cell
            else:
                cell = active.get(col)
                if cell is None or not cell["bbox"][1] < mid_y < cell["bbox"][3]:
                    continue
            if cell["text"]:
                cells.append(cell)
            else:
                empty.append(cell)
        rows.append(
            {
                "index": i,
                "bbox": box([table.bbox[0], edges[i], table.bbox[2], edges[i + 1]]),
                "cells": cells,
                "empty_cells": empty,
            }
        )
    if not any(len(r["cells"]) >= 2 for r in rows) and not (
        visually_checked and any(r["cells"] for r in rows)
    ):
        return None
    names = list(table.header.names or ())
    # A PDF table detector can split a single title or the end of a sentence
    # across columns above the grid. Require an independently transcribed row.
    externally_detected = bool(table.header.external)
    external_names = [compact(n) for n in names if n and n.strip()]
    external = externally_detected and len(external_names) >= 2 and external_names in reviewed_rows
    headers = {}
    if external or (not externally_detected and known_column_headers(names)):
        headers = {str(i): " ".join(n.split()) for i, n in enumerate(names) if n and n.strip()}
    result = {
        "id": group,
        "bbox": box(table.bbox),
        "rows": rows,
        "column_count": max(len(r.cells) for r in physical_rows),
        "column_headers": headers,
        "header_external": bool(external),
    }
    if externally_detected and not external:
        result["unconfirmed_external_header"] = {"names": names, "bbox": box(table.header.bbox)}
    if visually_checked:
        result["visually_verified_grid"] = True
    return result


def illustrated_options(source, detected, group):
    """Recover an open-sided option table from its filled headers and paired row rules."""
    area = pymupdf.Rect(detected.bbox)
    if len(detected.rows) != 1 or area.height > 28:
        return None
    paths = source.page.get_drawings()
    headers = sorted(
        (
            p["rect"]
            for p in paths
            if p["fill"] is not None
            and len(p["items"]) == 1
            and p["items"][0][0] == "re"
            and abs(p["rect"].y0 - area.y0) < 1
            and abs(p["rect"].y1 - area.y1) < 1
            and p["rect"].width > 25
            and area.x0 - 2 < p["rect"].x0 < area.x1
        ),
        key=lambda r: r.x0,
    )
    if len(headers) != 2 or not 0 <= headers[1].x0 - headers[0].x1 <= 8:
        return None
    names = [source.centered_text(r)[1] for r in headers]
    if [compact(n) for n in names] not in (["옵션", "설명"], ["option", "description"]):
        return None
    rules = [p["rect"] for p in paths if p["type"] == "s" and p["rect"].height < 0.1]
    end_positions = [
        {round(r.y0, 1) for r in rules if r.y0 > area.y1 and abs(r.x0 - h.x0) < 1 and abs(r.x1 - h.x1) < 1}
        for h in headers
    ]
    rows = []
    top = headers[0].y0
    for end in [headers[0].y1, *sorted(end_positions[0] & end_positions[1])]:
        # A paragraph that crosses the gutter ends this table.
        if any(
            line.rect[0] < headers[0].x1 - 2
            and line.rect[2] > headers[1].x0 + 2
            and top < (line.rect[1] + line.rect[3]) / 2 < end
            for line in source.lines
        ):
            break
        cells, empty = [], []
        for col, h in enumerate(headers):
            rect = (h.x0, top, h.x1, end)
            value = source.centered_text(rect)[1]
            cell = {"column": col, "origin_row": len(rows), "bbox": box(rect), "text": value}
            if not value:
                cell["graphic_candidates"] = source.cell_graphics(rect)
            (cells if value else empty).append(cell)
        if not cells or cells[0]["column"] != 0:
            break
        rows.append(
            {
                "index": len(rows),
                "bbox": box((headers[0].x0, top, headers[1].x1, end)),
                "cells": cells,
                "empty_cells": empty,
            }
        )
        top = end
    if len(rows) < 2:
        return None
    return {
        "id": group,
        "bbox": union([row["bbox"] for row in rows]),
        "rows": rows,
        "column_count": 2,
        "column_headers": dict(zip(("0", "1"), names)),
        "header_external": False,
        "geometry": "filled_headers_and_paired_horizontal_rules",
    }


def grids(page, source, filename, reviewed_text, *, reviewed_grids=()):
    results, skipped = [], []
    matched = set()
    rule_checks = []
    transcribed_rows = [cell_values(line) for line in reviewed_text.splitlines() if TABLE.match(line)]
    with table_extraction_lock:
        tables = page.find_tables(use_layout=False).tables
        for i, table in enumerate(tables):
            rect = pymupdf.Rect(table.bbox)
            verified = next(
                (
                    n
                    for n, ref in enumerate(reviewed_grids)
                    if max(abs(x - y) for x, y in zip(rect, ref["bbox"], strict=True)) < 0.5
                ),
                None,
            )
            reason = None
            if any(
                rect != pymupdf.Rect(other.bbox) and rect in pymupdf.Rect(other.bbox) for other in tables
            ):
                reason = "nested_drawing_grid"
            elif filename.startswith("QSG-") and not transcribed_rows:
                reason = "illustrated_guide_layout"
            elif len(table.rows) == 1 and rect.width < 0.10 * page.rect.width:
                reason = "small_drawing_or_label"
            if reason and verified is None:
                skipped.append({"bbox": box(rect), "reason": reason})
                continue
            group = f"pdf-{page.number + 1}-table-{i + 1}"
            candidate = illustrated_options(source, table, group)
            if candidate is None:
                if verified is None and source.single_row_cuts_word(table):
                    skipped.append({"bbox": box(rect), "reason": "column_boundary_crosses_word"})
                    continue
                candidate = table_grid(
                    table,
                    source,
                    group,
                    reviewed_rows=transcribed_rows,
                    visually_checked=verified is not None,
                )
            if (
                candidate
                and verified is None
                and filename.startswith("QSG-")
                and not any(
                    [compact(c["text"]) for c in row["cells"]] in transcribed_rows
                    for row in candidate["rows"]
                )
            ):
                skipped.append({"bbox": box(rect), "reason": "guide_grid_not_aligned_to_transcribed_rows"})
            elif candidate:
                results.append(candidate)
                if verified is not None:
                    if verified in matched:
                        raise ValueError(f"Duplicate grid at {filename} page {page.number + 1}")
                    matched.add(verified)
                    if "rule_clip" in reviewed_grids[verified]:
                        rule_checks.append((len(results) - 1, reviewed_grids[verified]))
            else:
                skipped.append({"bbox": box(rect), "reason": "insufficient_cell_geometry"})
        for index, review in rule_checks:
            clip = pymupdf.Rect(review["rule_clip"])
            paths = [
                p
                for p in page.get_drawings()
                if p["type"] == "s"
                and clip.contains(p["rect"])
                and min(p["rect"].width, p["rect"].height) < 0.1
                and max(p["rect"].width, p["rect"].height) > 18
            ]
            found = page.find_tables(
                clip=clip,
                paths=paths,
                use_layout=False,
                snap_tolerance=0.6,
                join_tolerance=1,
                edge_min_length=10,
            ).tables
            if (
                len(found) != 1
                or max(abs(a - b) for a, b in zip(found[0].bbox, review["physical_bbox"], strict=True))
                > 0.5
            ):
                raise ValueError(f"Verified ruling changed on {filename} page {page.number + 1}")
            revised = table_grid(
                found[0],
                source,
                results[index]["id"],
                reviewed_rows=transcribed_rows,
                visually_checked=True,
            )
            if not revised:
                raise ValueError(f"No cells in verified ruling on {filename} page {page.number + 1}")
            revised["geometry"] = "verified_straight_rules"
            results[index] = revised
    if len(matched) != len(reviewed_grids):
        raise ValueError(f"Visual grid no longer matches {filename} page {page.number + 1}")
    return results, skipped


def visible_cells(row):
    return [c for c in row["cells"] if c["text"].strip()]


def cell_values(text):
    first = text.split("\n", 1)[0].strip()
    values = re.findall(r"(?:\\.|[^|\\]|\\$)+", first)
    return [compact(re.sub(r"\\([\\|])", r"\1", v)) for v in values if v.strip()]


def attach_visual_readings(tables, readings, filename, page_number):
    for review in readings:
        matches = []
        for table in tables:
            for row in table["rows"]:
                if "label" in review:
                    anchored = any(compact(c["text"]) == compact(review["label"]) for c in row["cells"])
                else:
                    anchored = any(
                        c["column"] == review["column"] and compact(c["text"]) == compact(review["header"])
                        for c in table["rows"][0]["cells"]
                    )
                if not anchored:
                    continue
                for cell in (*row["cells"], *row["empty_cells"]):
                    if (
                        cell["origin_row"] == row["index"]
                        and cell["column"] == review["column"]
                        and max(abs(x - y) for x, y in zip(cell["bbox"], review["bbox"], strict=True)) < 0.5
                    ):
                        matches.append(cell)
        if len(matches) != 1:
            raise ValueError(f"Visual transcription no longer matches {filename}, PDF page {page_number}")
        matches[0]["visual_transcription"] = review["caption"]


def document_rows(blocks, tables, origins):
    candidates = {i: cell_values(b.text) for i, b in enumerate(blocks) if b.kind == "table_row"}
    # Repeated text on one page can appear under different headings. Assign a
    # reviewed row a position only if both the text and the source row are unique.
    signatures = Counter()
    for table in tables:
        for row in table["rows"]:
            cells = visible_cells(row)
            signatures.update(
                {
                    tuple(compact(c["text"]) for c in cells),
                    tuple(compact(c["text"]) for c in cells if c["origin_row"] == row["index"]),
                }
            )
    taken = set()
    for table in tables:
        for row in table["rows"]:
            cells = visible_cells(row)
            if not cells:
                captions = [
                    c
                    for c in row["empty_cells"]
                    if c.get("visual_transcription") and c["origin_row"] == row["index"]
                ]
                if captions:
                    row["block_index"] = len(blocks)
                    blocks.append(
                        ContentBlock(
                            kind="figure",
                            text="\n".join(c["visual_transcription"] for c in captions),
                            group_id=table["id"],
                            bbox=union([c["bbox"] for c in captions]),
                        )
                    )
                    origins.append("reviewed_pdf_figure")
                continue
            headings = table["column_headers"] if row["index"] or table["header_external"] else {}
            own = tuple(compact(c["text"]) for c in cells if c["origin_row"] == row["index"])
            complete = tuple(compact(c["text"]) for c in cells)
            unique = {values for values in (own, complete) if signatures[values] == 1}
            matches = []
            if len(own) >= 2 and len("".join(own)) >= 6:
                matches = [i for i, v in candidates.items() if i not in taken and tuple(v) in unique]
            elif table.get("visually_verified_grid") and len(complete) == 1 and complete in unique:
                matches = [i for i, v in candidates.items() if i not in taken and "".join(v) == complete[0]]
            if len(matches) == 1:
                ix = matches[0]
                taken.add(ix)
                updates = {"bbox": tuple(row["bbox"]), "group_id": table["id"]}
                if table.get("visually_verified_grid") and len(complete) == 1 and len(candidates[ix]) > 1:
                    # A reviewed Markdown delimiter can cut a word inside one native cell.
                    # Keep the original markup for audit and move only that delimiter.
                    before = blocks[ix].text
                    columns = [""] * table["column_count"]
                    columns[cells[0]["column"]] = " ".join(cells[0]["text"].split()).replace("|", "\\|")
                    _, newline, remaining = before.partition("\n")
                    corrected = "| " + " | ".join(columns) + " |" + newline + remaining
                    row["reviewed_markup_repair"] = {"before": before, "after": corrected}
                    updates["text"] = corrected
                missing = [
                    c["text"]
                    for c in cells
                    if c["origin_row"] != row["index"] and compact(c["text"]) not in candidates[ix]
                ]
                if missing:
                    updates["text"] = "[원본 표의 병합 셀] " + " | ".join(missing) + "\n" + blocks[ix].text
                if headings:
                    updates["text"] = (
                        "[원본 열 제목] "
                        + " | ".join(f"{int(i) + 1}열 {h}" for i, h in headings.items())
                        + "\n"
                        + updates.get("text", blocks[ix].text)
                    )
                blocks[ix] = blocks[ix].model_copy(update=updates)
                origins[ix] = "reviewed_and_pdf_grid"
            else:
                # Preserve all cell values in physical column order, including a
                # vertically merged label only on the rows its rectangle covers.
                text = " | ".join(
                    f"{headings[str(c['column'])]}: {c['text']}"
                    if str(c["column"]) in headings
                    else c["text"]
                    for c in cells
                )
                ix = len(blocks)
                blocks.append(
                    ContentBlock(kind="table_row", text=text, bbox=row["bbox"], group_id=table["id"])
                )
                origins.append("pdf_grid")
            row["block_index"] = ix
            for cell in (*cells, *row["empty_cells"]):
                if caption := cell.get("visual_transcription"):
                    blocks[ix].text += "\n[원본 시각 전사] " + caption
                elif table.get("geometry") and cell.get("graphic_candidates"):
                    blocks[ix].text += f"\n[{headings.get(str(cell['column']), '표')} 그림]"
            models = [
                name
                for cell in cells
                if compact(headings.get(str(cell["column"]), ""))
                in {"모델", "적용모델", "관련모델", "model", "models"}
                for name in find_models(cell["text"])
            ]
            if models:
                blocks[ix].applicable_models = list(dict.fromkeys(models))


def add_native_lines(blocks, source, origins, page):
    full_text = compact(render_blocks(blocks))
    without_separators = full_text.replace("|", "")
    seen = set()
    pending = []
    eligible = 0

    def flush():
        if pending:
            text = "\n".join(line.visible.strip() for line in pending)
            blocks.append(
                ContentBlock(kind=line_kind(text), text=text, bbox=union([line.rect for line in pending]))
            )
            origins.append("pdf_text")
            pending.clear()

    for line in source.lines:
        token = compact(line.visible)
        # Printed footer, native breadcrumb and isolated artwork callout labels
        # remain available in the original page text and figure, outside prose.
        allowed = sum(c.isalnum() for c in token) >= 5 or re.search(
            r"\d(?:mm|cm|kg|gsm|mb|gb|매|장|쪽|초|분|시간|%)", token
        )
        breadcrumb = (
            line.visible.lstrip().startswith(("Home >", "홈 >")) and line.rect[1] < page.rect.height * 0.14
        )
        if not allowed or breadcrumb:
            flush()
            continue
        eligible += 1
        if token in full_text or token in without_separators or token in seen:
            flush()
            continue
        if pending and pending[-1].block != line.block:
            flush()
        pending.append(line)
        seen.add(token)
    flush()
    return eligible


def link_continuations(pages):
    links = []
    for left, right in pairwise(pages):
        a, b = left["pdf_page"], right["pdf_page"]
        if a + 1 != b or not left.get("section_path") or left["section_path"] != right.get("section_path"):
            continue
        lm, rm = [p["import_metadata"]["pdf_structure"] for p in (left, right)]
        tails = [t["rows"][-1] for t in lm["tables"] if t["bbox"][3] >= 0.90 * lm["height"]]
        heads = [t["rows"][0] for t in rm["tables"] if t["bbox"][1] <= 0.09 * rm["height"]]
        if len(tails) != 1 or len(heads) != 1:
            continue
        tail, head = tails[0], heads[0]
        tc, hc = visible_cells(tail), visible_cells(head)
        if len(tc) != 2 or len(hc) != 2 or not MODEL_LIST.fullmatch("".join(hc[0]["text"].split())):
            continue
        if any(max(abs(x["bbox"][i] - y["bbox"][i]) for i in (0, 2)) > 2 for x, y in zip(tc, hc)):
            continue
        if any(v["origin_row"] != tail["index"] for v in tc) or any(
            v["origin_row"] != head["index"] for v in hc
        ):
            continue
        label, value, models, condition = [" ".join(c["text"].split()) for c in (*tc, *hc)]
        if (
            len(label) > 70
            or len(condition) > 100
            or not re.search(r"\d", value)
            or not re.search(r"\d", condition)
        ):
            continue
        source_pages = [a, b]
        group = f"continued-table-{a}-{b}"
        # Include both physical page references with their own values. Keep
        # both original per-page rows and each source rectangle unmodified.
        summary = f"[표 계속, PDF {a}쪽] {label} | {value}\n[PDF {b}쪽] {models} | {condition}"
        link = {
            "source_file": left["source_file"],
            "pages": source_pages,
            "source_bboxes": [tail["bbox"], head["bbox"]],
            "source_blocks": [tail["block_index"], head["block_index"]],
            "group_id": group,
            "text": summary,
        }
        for p, row, meta in [(left, tail, lm), (right, head, rm)]:
            p["blocks"].append(
                ContentBlock(
                    kind="table_row", text=summary, group_id=group, applicable_models=find_models(models)
                ).model_dump(exclude_none=True)
            )
            meta["origins"].append("linked_pdf_rows")
            meta["continuation"] = {**link, "local_source_block": row["block_index"]}
        links.append(link)
    return links


def reparse(content, pdf_dir, *, visual_review=None):
    supplied = json.loads(content)
    ManualPages.model_validate(supplied)
    by_file = defaultdict(list)
    for record in supplied["pages"]:
        by_file[record["source_file"]].append(record)
    report = {"source_content_sha256": checksum(content), "documents": {}, "continuations": []}
    for filename, records in sorted(by_file.items()):
        if Path(filename).name != filename:
            raise ValueError("Expected a PDF filename")
        records.sort(key=lambda p: p["pdf_page"])
        file = pdf_dir / filename
        digest = sha256_file(file)
        review = (visual_review or {}).get(filename, {})
        if review and review["source_sha256"] != digest:
            raise ValueError(f"PDF fingerprint changed for visual transcriptions of {filename}")
        visual_pages = defaultdict(list)
        grid_pages = defaultdict(list)
        corrections = defaultdict(list)
        for edit in review.get("text_corrections", []):
            corrections[edit["page"]].append(edit)
        for grid in review.get("grids", []):
            grid_pages[grid["page"]].append(grid)
        for reading in review.get("cells", []):
            visual_pages[reading["page"]].append(reading)
        doc_counts, kinds, origin_counts = Counter(), Counter(), Counter()
        with pymupdf.open(file) as pdf:
            if [p["pdf_page"] for p in records] != list(range(1, len(pdf) + 1)):
                raise ValueError(f"Transcription must cover every physical page of {filename}")
            if any(n < 1 or n > len(pdf) for n in (*visual_pages, *grid_pages, *corrections)):
                raise ValueError(f"Unknown visual transcription page in {filename}")
            cache = {}
            for record in records:
                page = pdf[record["pdf_page"] - 1]
                old = record.get("text")
                if old is None or record.get("blocks"):
                    raise ValueError("Expected a complete page transcription before adding blocks")
                provenance = record.get("provenance") or {}
                if provenance.get("source_sha256") and provenance["source_sha256"] != digest:
                    raise ValueError(f"PDF fingerprint changed for {filename}")
                source = PageSource(page, verified_fonts(page, cache))
                blocks = reviewed_blocks(old)
                origins = ["reviewed_text"] * len(blocks)
                for i, block in enumerate(blocks):
                    rect = source.locate(block.text)
                    if rect:
                        block.bbox = tuple(rect)
                        origins[i] = "reviewed_and_pdf_text"
                    if block.kind == "figure":
                        models = find_models(block.text)
                        if models and "그림의 모델]" in block.text:
                            block.applicable_models = models
                tables, skipped = grids(
                    page, source, filename, old, reviewed_grids=grid_pages[record["pdf_page"]]
                )
                attach_visual_readings(
                    tables, visual_pages[record["pdf_page"]], filename, record["pdf_page"]
                )
                corrected = []
                for edit in corrections[record["pdf_page"]]:
                    indices = [i for i, b in enumerate(blocks) if b.text == edit["before"]]
                    rows = [
                        r
                        for t in tables
                        if t.get("visually_verified_grid")
                        for r in t["rows"]
                        if max(abs(a - b) for a, b in zip(r["bbox"], edit["bbox"], strict=True)) < 0.5
                    ]
                    if len(indices) != 1 or len(rows) != 1:
                        raise ValueError(
                            f"Reviewed text or its source position changed in {filename} page {page.number + 1}"
                        )
                    ix = indices[0]
                    blocks[ix].text = edit["after"]
                    blocks[ix].bbox = tuple(rows[0]["bbox"])
                    origins[ix] = "visually_corrected_text"
                    corrected.append({**edit, "block_index": ix})
                document_rows(blocks, tables, origins)
                checked = add_native_lines(blocks, source, origins, page)
                record["blocks"] = [b.model_dump(exclude_none=True) for b in blocks]
                record.pop("text")
                metadata = dict(record.get("import_metadata") or {})
                metadata["pdf_structure"] = {
                    "height": page.rect.height,
                    "width": page.rect.width,
                    "source_sha256": digest,
                    "reviewed_text_sha256": checksum(old),
                    "origins": origins,
                    "tables": tables,
                    "excluded_grid_candidates": skipped,
                    "native_lines_checked": checked,
                }
                if corrected:
                    metadata["pdf_structure"]["text_corrections"] = corrected
                record["import_metadata"] = metadata
                record["provenance"] = {"source_sha256": digest, "parent_content_sha256": checksum(old)}
                doc_counts.update(
                    pages=1,
                    table_grids=len(tables),
                    unconfirmed_grids=len(skipped),
                    native_lines_checked=checked,
                )
            report["continuations"].extend(link_continuations(records))
        for record in records:
            kinds.update(b["kind"] for b in record["blocks"])
            origin_counts.update(record["import_metadata"]["pdf_structure"]["origins"])
        report["documents"][filename] = {
            **doc_counts,
            "source_sha256": digest,
            "block_kinds": dict(kinds),
            "origins": dict(origin_counts),
        }
    ManualPages.model_validate(supplied)
    result = json.dumps(supplied, ensure_ascii=False, separators=(",", ":"))
    report["output_sha256"] = checksum(result)
    return result, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--pdf-dir", type=Path, required=True)
    parser.add_argument(
        "--visual-review", type=Path, help="Optional coordinate-checked visual transcriptions"
    )
    args = parser.parse_args()
    paths = [args.input, args.output, args.report]
    if args.visual_review:
        paths.append(args.visual_review)
    if len({p.resolve() for p in paths}) != len(paths):
        parser.error("Inputs, structured output and report must use different paths")
    visual = json.loads(args.visual_review.read_text()) if args.visual_review else None
    output, report = reparse(args.input.read_text(), args.pdf_dir, visual_review=visual)
    args.output.write_text(output)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
