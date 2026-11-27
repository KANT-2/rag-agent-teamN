"""Join soft PDF line wraps in reviewed Korean manual blocks using original line coordinates.

Usage: python scripts/reflow_pdf_lines.py reviewed-pages.json pdf-directory output.json audit.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import pymupdf

if not __package__:  # Support python scripts/reflow_pdf_lines.py.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.files import sha256_file

WORD = re.compile(r"[가-힣A-Za-z0-9]+")
BOUNDARY = re.compile(r"^(?:열\s*\d+\s*[:：]|[•●▪▶]|\d+[.)]\s|[a-z][.)]\s|[-–]\s|\|)")
BULLET = re.compile(r"^[•●▪]$")
SENTENCE = re.compile(r"[.!?。！？][’”\])]?$")
MODEL = re.compile(r"^(?:DCP|MFC|HL|FAX)[-‐‑]", re.IGNORECASE)
STEP_NUMBER = re.compile(r"(?:\d+|[a-zA-Z])[.)]")
CELL_LABEL = re.compile(r"^열 (\d+): ", re.MULTILINE)


def compact(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


@dataclass(frozen=True)
class Line:
    text: str
    box: tuple
    fingerprint: str
    body_start: float | None = None


@dataclass(frozen=True)
class Boundary:
    left: Line
    right: Line
    same_baseline: bool
    end_gap: float
    layout: str = "aligned"


def original_lines(pdf_page):
    boundaries = []
    vocabulary = []
    for block in pdf_page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        lines = []
        for source in block.get("lines", []):
            if tuple(source.get("dir", (1, 0))) != (1, 0):
                continue
            text = "".join(span["text"] for span in source["spans"])
            if not text.strip():
                continue
            spans = [span for span in source["spans"] if span["text"].strip()]
            body_start = (
                spans[1]["bbox"][0]
                if len(spans) > 1 and STEP_NUMBER.fullmatch(spans[0]["text"].strip())
                else None
            )
            lines.append(Line(text, tuple(source["bbox"]), compact(text), body_start))
            vocabulary.append(text)
        if len(lines) < 2:
            continue
        edge = max(line.box[2] for line in lines)
        for left, right in pairwise(lines):
            x0, y0, x1, y1 = left.box
            dx = right.box[0] - x0
            dy = right.box[1] - y0
            h = max(y1 - y0, 1.0)
            if (
                BULLET.fullmatch(left.text.strip())
                and abs(dy) <= 0.5 * h
                and x1 - 1 <= right.box[0] <= x1 + 29
            ):
                boundaries.append(Boundary(left, right, True, 0))
            elif 0.60 * h <= dy <= 1.70 * h and abs(dx) <= max(4.0, 0.45 * h):
                boundaries.append(Boundary(left, right, False, edge - x1))
            elif (
                0.60 * h <= dy <= 1.70 * h
                and left.body_start is not None
                and abs(right.box[0] - left.body_start) <= 2
                and left.body_start > x0
            ):
                boundaries.append(
                    Boundary(left, right, False, edge - x1, "hanging_indent")
                )
    return boundaries, vocabulary


def in_block(line, box):
    if box is None:
        return True
    x = (line.box[0] + line.box[2]) / 2
    y = (line.box[1] + line.box[3]) / 2
    return box[0] - 2 <= x <= box[2] + 2 and box[1] - 2 <= y <= box[3] + 2


def corresponds(text, source, *, tail):
    size = min(12, len(text), len(source))
    if size == 0:
        return False
    return text[-size:] == source[-size:] if tail else text[:size] == source[:size]


class Spacing:
    def __init__(self, lines):
        self.words = Counter()
        self.pairs = Counter()
        for line in lines:
            terms = list(WORD.finditer(line))
            self.words.update(t[0] for t in terms)
            for left_word, right_word in pairwise(terms):
                if line[left_word.end() : right_word.start()].isspace():
                    self.pairs[left_word[0], right_word[0]] += 1
        from kiwipiepy import Kiwi

        self.kiwi = Kiwi(num_workers=1)

    def between(self, left, right):
        a = re.search(r"[가-힣A-Za-z0-9]+$", left)
        b = WORD.match(right)
        if left.endswith("/") and MODEL.match(right):
            return "", "model_list"
        if not a or not b:
            if right.startswith((",", ".", ")", "]", ":", "%")):
                return "", "punctuation"
            return " ", "punctuation"
        combined = a[0] + b[0]
        joined, apart = self.words[combined], self.pairs[a[0], b[0]]
        if joined != apart and max(joined, apart):
            return ("" if joined > apart else " "), "source_spelling"
        if re.search("[가-힣]", combined):
            _, spaces = self.kiwi.glue(
                [left[-60:], right[:60]], return_space_insertions=True
            )
            return (" " if spaces[0] else ""), "korean_spacing"
        return " ", "separate_words"


def cell_fields(text):
    """Read the numbered column labels emitted by table_blocks, keeping their order."""
    labels = list(CELL_LABEL.finditer(text))
    if not labels or labels[0].start() != 0:
        return []
    ends = [m.start() - 1 for m in labels[1:]] + [len(text)]
    return [(int(m[1]) - 1, m[0], text[m.end() : end]) for m, end in zip(labels, ends)]


@dataclass
class PhysicalCell:
    text: str
    wraps: dict


def physical_cell(box, native):
    x0, y0, x1, y1 = box
    lines = []
    for block, raw in native:
        a, b, c, d = raw["bbox"]
        if c <= x0 or d <= y0 or x1 <= a or y1 <= b:
            continue
        chars = []
        for span in raw["spans"]:
            for ch in span["chars"]:
                a, b, c, d = ch["bbox"]
                if x0 <= (a + c) / 2 < x1 and y0 <= (b + d) / 2 < y1:
                    chars.append(ch)
        text = "".join(ch["c"] for ch in chars)
        if not text.strip():
            continue
        xs, ys, xe, ye = zip(*(ch["bbox"] for ch in chars))
        line = Line(text, (min(xs), min(ys), max(xe), max(ye)), compact(text))
        lines.append((block, line))
    offset, wraps = 0, {}
    for (first, left), (second, right) in pairwise(lines):
        offset += len(left.fingerprint)
        h = max(left.box[3] - left.box[1], 1)
        if (
            first == second
            and 0.60 * h <= right.box[1] - left.box[1] <= 1.70 * h
            and abs(right.box[0] - left.box[0]) <= max(4, 0.45 * h)
            and x1 - left.box[2] <= max(16, 2 * h)
        ):
            wraps[offset] = Boundary(left, right, False, x1 - left.box[2], "pdf_cell")
    return PhysicalCell("".join(line.fingerprint for _, line in lines), wraps)


def match_table_cells(page, blocks):
    """Resolve each reviewed row against every populated column of a physical PDF row."""
    groups = defaultdict(list)
    for i, block in enumerate(blocks):
        if block["kind"] != "table_row" or not block.get("bbox"):
            continue
        fields = cell_fields(block["text"])
        if fields and any("\n" in value for _, _, value in fields):
            groups[tuple(block["bbox"])].append((i, fields))
    if not groups:
        return {}
    native = [
        (i, line)
        for i, block in enumerate(
            page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_TEXT, sort=True)["blocks"]
        )
        for line in block.get("lines", [])
        if tuple(line["dir"]) == (1, 0)
    ]
    matches = {}
    for grid in page.find_tables(paths=page.get_drawings(), use_layout=False).tables:
        candidates = [
            g for g in groups if max(abs(a - b) for a, b in zip(g, grid.bbox)) < 1
        ]
        if len(candidates) != 1:
            continue
        by_box = {
            box: physical_cell(box, native)
            for box in {box for row in grid.rows for box in row.cells if box}
        }
        # A merged cell remains in its original column until its bottom ruling.
        rows, active = [], {}
        for row in grid.rows:
            for col, box in enumerate(row.cells):
                if box:
                    active[col] = box
            rows.append(
                {
                    col: box
                    for col, box in active.items()
                    if box[1] - 0.1 <= row.bbox[1] < box[3] - 0.1
                }
            )
        for i, fields in groups[candidates[0]]:
            content = {col: compact(value) for col, _, value in fields}
            aligned = [
                row
                for row in rows
                if all(
                    col in row and by_box[row[col]].text == value
                    for col, value in content.items()
                )
            ]
            if aligned:
                # Duplicate rows can still unambiguously refer to the same merged cell.
                cells = {}
                for col in content:
                    boxes = {row[col] for row in aligned}
                    if len(boxes) == 1:
                        cells[col] = by_box[boxes.pop()]
                matches[i] = cells
    return matches


def reflow_cells(text, cells, spacing):
    rendered, repairs = [], []
    for col, label, value in cell_fields(text):
        cell = cells.get(col)
        if not cell or cell.text != compact(value):
            rendered.append(label + value)
            continue
        lines = value.split("\n")
        result, offset = [lines[0]], 0
        for left, right in pairwise(lines):
            offset += len(compact(left))
            p = cell.wraps.get(offset)
            a, b = left.strip(), right.strip()
            level = a.lower() in {"레벨", "level"} and b.isdecimal()
            if (
                not p
                or not a
                or not b
                or BOUNDARY.match(b)
                or b.startswith((">>", "•"))
                or a.endswith((":", "：", "|"))
                or SENTENCE.search(a)
                or (a.endswith(("]", ")")) and b.startswith(("[", "(")))
                or ((a.isdecimal() or b.isdecimal()) and not level)
            ):
                result.append(right)
                continue
            sep, why = spacing.between(a, b)
            if level or p.left.text[-1].isspace() or p.right.text[0].isspace():
                sep, why = " ", "source_space" if not level else "level_number"
            if (
                not level
                and len(p.left.fingerprint) < 5
                and not (
                    (not sep and why == "source_spelling")
                    # A menu label may wrap over three or more lines. Read both
                    # ends from the complete matched cell, independent of prior joins.
                    or (
                        cell.text.rfind("[", 0, offset)
                        > cell.text.rfind("]", 0, offset)
                        and re.match(r"^[^\[\]]*\]", cell.text[offset:])
                    )
                )
            ):
                result.append(right)
                continue
            result[-1] = result[-1].rstrip(" \t") + sep + right.lstrip(" \t")
            repairs.append(
                {
                    "left": a[-36:],
                    "right": b[:36],
                    "column": col + 1,
                    "space": bool(sep),
                    "reason": why,
                    "layout": p.layout,
                    "bbox_left": p.left.box,
                    "bbox_right": p.right.box,
                }
            )
        rendered.append(label + "\n".join(result))
    return "\n".join(rendered), repairs


def reflow_block(block, boundaries, spacing):
    lines = block["text"].split("\n")
    out = [lines[0]]
    decisions = []
    for original_left, original_right in pairwise(lines):
        left, right = original_left.strip(), original_right.strip()
        keep = (
            not left
            or not right
            or block["kind"]
            not in {"table_row", "paragraph", "procedure", "warning", "error"}
        )
        keep = (
            keep
            or BOUNDARY.match(right)
            or SENTENCE.search(left)
            or left.endswith((":", "：", "|"))
        )
        if not keep:
            a, b = compact(left), compact(right)
            candidates = [
                p
                for p in boundaries
                if in_block(p.left, block.get("bbox"))
                and in_block(p.right, block.get("bbox"))
                and corresponds(a, p.left.fingerprint, tail=True)
                and corresponds(b, p.right.fingerprint, tail=False)
            ]
            if len(candidates) == 1:
                p = candidates[0]
                if p.same_baseline and BULLET.fullmatch(left):
                    sep, reason = " ", "bullet_with_its_text"
                elif (
                    not p.same_baseline
                    and not re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", left)
                    and not re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", right)
                    and len(p.left.fingerprint) >= 5
                    and p.end_gap <= max(13, (p.left.box[3] - p.left.box[1]) * 1.65)
                ):
                    if p.left.text[-1].isspace() or p.right.text[0].isspace():
                        sep, reason = " ", "source_space"
                    else:
                        sep, reason = spacing.between(left, right)
                else:
                    out.append(original_right)
                    continue
                out[-1] = out[-1].rstrip(" \t") + sep + original_right.lstrip(" \t")
                decisions.append(
                    {
                        "left": left[-36:],
                        "right": right[:36],
                        "space": bool(sep),
                        "reason": reason,
                        "layout": p.layout,
                        "bbox_left": p.left.box,
                        "bbox_right": p.right.box,
                    }
                )
                continue
        out.append(original_right)
    text = "\n".join(out)
    if re.sub(r"\s", "", block["text"]) != re.sub(r"\s", "", text):
        raise ValueError("Non-whitespace source text changed")
    return text, decisions


def apply(source, pdfs, *, additional_only=False):
    pages = source["pages"]
    files = sorted({p["source_file"] for p in pages})
    positions = {}
    tables = {}
    lines = []
    for filename in files:
        if Path(filename).name != filename:
            raise ValueError("Expected a PDF filename")
        path = pdfs / filename
        digest = sha256_file(path)
        group = [p for p in pages if p["source_file"] == filename]
        with pymupdf.open(path) as pdf:
            for p in group:
                if p["provenance"]["source_sha256"] != digest:
                    raise ValueError(f"{filename} source digest mismatch")
                page = pdf[p["pdf_page"] - 1]
                boundaries, vocabulary = original_lines(page)
                key = filename, p["pdf_page"]
                positions[key] = boundaries
                tables[key] = match_table_cells(page, p["blocks"])
                lines.extend(vocabulary)
    spacing = Spacing(lines)
    audit = []
    for p in pages:
        f, n = p["source_file"], p["pdf_page"]
        results = []
        before = 0
        after = 0
        regular = [pair for pair in positions[f, n] if pair.layout == "aligned"]
        hanging = [pair for pair in positions[f, n] if pair.layout == "hanging_indent"]
        for i, b in enumerate(p["blocks"]):
            before += b["text"].count("\n")
            prior_text = b["text"]
            decisions = []
            if not additional_only:
                b["text"], decisions = reflow_block(b, regular, spacing)
            if hanging and b["kind"] == "procedure":
                b["text"], extra = reflow_block(b, hanging, spacing)
                decisions.extend(extra)
            if tables[f, n].get(i):
                b["text"], extra = reflow_cells(b["text"], tables[f, n][i], spacing)
                decisions.extend(extra)
            if re.sub(r"\s", "", prior_text) != re.sub(r"\s", "", b["text"]):
                raise ValueError(f"{f} page {n} block {i} lost source characters")
            after += b["text"].count("\n")
            results.extend(
                dict(block=i, kind=b["kind"], **decision) for decision in decisions
            )
        assert before - after == len(results)
        audit.append(
            {
                "file": f,
                "pdf_page": n,
                "before": before,
                "after": after,
                "repairs": results,
            }
        )
        if results:
            review = p["import_metadata"]["review"]
            previous = review.get("line_wraps", {}).get("repaired", 0)
            review["line_wraps"] = {
                "repaired": previous + len(results)
                if additional_only
                else len(results),
                "source": "native_pdf_line_pairs",
            }
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "pdf_dir", "output", "audit"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--additional-only",
        action="store_true",
        help="Apply cell and hanging-indent checks to an already reflowed version",
    )
    args = parser.parse_args()
    source = json.loads(args.input.read_text())
    audit = apply(source, args.pdf_dir, additional_only=args.additional_only)
    for path, data in ((args.output, source), (args.audit, audit)):
        with path.open("w") as file:
            json.dump(data, file, ensure_ascii=False, separators=(",", ":"))
    print(
        sum(len(p["repairs"]) for p in audit), "source-aligned line joins", flush=True
    )


if __name__ == "__main__":
    main()
