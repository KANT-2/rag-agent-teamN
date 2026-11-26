"""Join soft PDF line wraps in reviewed Korean manual blocks using original line coordinates.

Usage: python scripts/reflow_pdf_lines.py reviewed-pages.json pdf-directory output.json audit.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import pymupdf

WORD = re.compile(r"[가-힣A-Za-z0-9]+")
BOUNDARY = re.compile(r"^(?:열\s*\d+\s*[:：]|[•●▪▶]|\d+[.)]\s|[a-z][.)]\s|[-–]\s|\|)")
BULLET = re.compile(r"^[•●▪]$")
SENTENCE = re.compile(r"[.!?。！？][’”\])]?$")
MODEL = re.compile(r"^(?:DCP|MFC|HL|FAX)[-‐‑]", re.IGNORECASE)


def compact(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


@dataclass(frozen=True)
class Line:
    text: str
    box: tuple
    fingerprint: str


@dataclass(frozen=True)
class Boundary:
    left: Line
    right: Line
    same_baseline: bool
    end_gap: float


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
            lines.append(Line(text, tuple(source["bbox"]), compact(text)))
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


def apply(source, pdfs):
    pages = source["pages"]
    files = sorted({p["source_file"] for p in pages})
    positions = {}
    lines = []
    for filename in files:
        if Path(filename).name != filename:
            raise ValueError("Expected a PDF filename")
        path = pdfs / filename
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        group = [p for p in pages if p["source_file"] == filename]
        with pymupdf.open(path) as pdf:
            for p in group:
                if p["provenance"]["source_sha256"] != digest:
                    raise ValueError(f"{filename} source digest mismatch")
                boundaries, vocabulary = original_lines(pdf[p["pdf_page"] - 1])
                positions[filename, p["pdf_page"]] = boundaries
                lines.extend(vocabulary)
    spacing = Spacing(lines)
    audit = []
    for p in pages:
        f, n = p["source_file"], p["pdf_page"]
        results = []
        before = 0
        after = 0
        for i, b in enumerate(p["blocks"]):
            before += b["text"].count("\n")
            b["text"], decisions = reflow_block(b, positions[f, n], spacing)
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
            p["import_metadata"]["review"]["line_wraps"] = {
                "repaired": len(results),
                "source": "native_pdf_line_pairs",
            }
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "pdf_dir", "output", "audit"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    source = json.loads(args.input.read_text())
    audit = apply(source, args.pdf_dir)
    for path, data in ((args.output, source), (args.audit, audit)):
        with path.open("w") as file:
            json.dump(data, file, ensure_ascii=False, separators=(",", ":"))
    print(
        sum(len(p["repairs"]) for p in audit), "source-aligned line joins", flush=True
    )


if __name__ == "__main__":
    main()
