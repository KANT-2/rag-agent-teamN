"""Repair aligned manual-page text against PDF glyphs, wrapped identifiers and split table rows."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf

from app.core.files import sha256_file
from app.core.parsing.pymupdf_parser import table_extraction_lock
from app.operators._external_corrections import apply_verified_corrections


# Glyph shapes were checked on the rendered control-panel and cross-reference pages.
FONT_HASHES = {
    "BSymbolFont": "fe36b1510e149ab85659f1711e9317a732b39b89066ae18581b4abe92a91c6e9",
    "BSymbolFont-Bold": "8ac6b5669cfa82436e0902a1faddb5ac2ebc7cf795ce2c5ee85f11fab2f31a54",
}
SYMBOLS = {"a": "▲", "b": "▼", "c": "▶", "d": "◀", "u": "➤"}
BOLD = re.compile(r"(?<!\*)\*\*(?=\S)([^*\n]+?)(?<=\S)\*\*(?!\*)")
CODE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
MODEL_LIST = re.compile(r"\((?:[A-Z]{2,4}-[A-Z0-9]+/)*[A-Z]{2,4}-[A-Z0-9]+\)")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def verified_fonts(page, cache):
    families = defaultdict(set)
    for xref, _, _, name, *_ in page.get_fonts():
        family = name.rsplit("+", 1)[-1]
        if family in FONT_HASHES:
            if xref not in cache:
                cache[xref] = hashlib.sha256(page.parent.extract_font(xref)[3]).hexdigest()
            families[family].add(cache[xref])
    return {name for name, hashes in families.items() if hashes == {FONT_HASHES[name]}}


def recover_inline(text: str, blocks: list[dict], fonts: set[str]):
    # Index the original page spans. Only a glyph at the same position in an
    # unambiguous, whitespace-insensitive source line may change a letter.
    source = defaultdict(set)
    wraps = set()
    for block in blocks:
        previous = ""
        for line in block.get("lines", []):
            raw = "".join(s["text"] for s in line["spans"])
            original, decoded = [], []
            for span in line["spans"]:
                for char in span["text"]:
                    if not char.isspace():
                        original.append(char)
                        decoded.append(SYMBOLS.get(char, char) if span["font"] in fonts else char)
            source["".join(original)].add("".join(decoded))
            left = re.search(r"([a-zA-Z0-9._-]+/)$", previous.rstrip())
            right = re.match(r"([a-zA-Z0-9._-]+)", raw.lstrip())
            if left and right:
                wraps.add((left[1], right[1]))
            previous = raw
    # Asterisks inside inline codes can be part of a command. Mask them only
    # for locating emphasis delimiters, then copy the original source spans.
    masked = CODE.sub(lambda match: match[0].replace("*", "\ufffc"), text)
    bold_spans = list(BOLD.finditer(masked))
    parts, cursor = [], 0
    for span in bold_spans:
        parts.extend((text[cursor:span.start()], text[span.start(1):span.end(1)]))
        cursor = span.end()
    parts.append(text[cursor:])
    cleaned, code_count = CODE.subn(r"\1", "".join(parts))
    positions = [i for i, char in enumerate(cleaned) if not char.isspace()]
    compact = "".join(cleaned[i] for i in positions)
    changes = {}
    for original, values in source.items():
        if len(original) < 5 or len(values) != 1:
            continue
        decoded = next(iter(values))
        if decoded == original:
            continue
        start = 0
        while (offset := compact.find(original, start)) >= 0:
            for j, (a, b) in enumerate(zip(original, decoded)):
                if a != b:
                    changes[positions[offset+j]] = b
            start = offset + len(original)
    cleaned = "".join(changes.get(i, char) for i, char in enumerate(cleaned))
    joined = 0
    for left, right in sorted(wraps):
        pattern = r"(?<![A-Za-z0-9._-])" + re.escape(left) + r"[ \t\r\n]+" + re.escape(right) + r"(?![A-Za-z0-9._-])"
        cleaned, n = re.subn(pattern, lambda _: left+right, cleaned)
        joined += n
    return cleaned, Counter(bold=len(bold_spans), inline_code=code_count, glyphs=len(changes), wrapped_identifiers=joined)


def split_row(left, right):
    """Return a label only when the closing and reopening rows' actual cell edges agree."""
    with table_extraction_lock:
        ends = [t for t in left.find_tables(use_layout=False).tables if t.bbox[3] >= .90*left.rect.height]
        starts = [t for t in right.find_tables(use_layout=False).tables if t.bbox[1] <= .09*right.rect.height]
        if len(ends) != 1 or len(starts) != 1:
            return None
        tail = [pymupdf.Rect(cell) for cell in ends[0].rows[-1].cells if cell]
        head = [pymupdf.Rect(cell) for cell in starts[0].rows[0].cells if cell]
        if len(tail) != len(head) or len(head) < 2:
            return None
        if any(max(abs(a.x0-b.x0),abs(a.x1-b.x1))>2 for a,b in zip(tail, head)):
            return None
        label = " ".join(left.get_textbox(tail[0]).split())
        models = "".join(right.get_textbox(head[0]).split())
        condition = " ".join(right.get_textbox(head[-1]).split())
        if not 2 <= len(label) <= 70 or not MODEL_LIST.fullmatch(models) or not condition or len(condition)>100:
            return None
        return label, models, condition


def repair(content: str, pdf_dir: Path, manifests=()):
    original = json.loads(content)["pages"]
    parent = {(p["source_file"],p["pdf_page"]):p for p in original}
    if len(parent)!=len(original):
        raise ValueError("Duplicate physical page")
    figures = []
    for manifest in manifests:
        content, review = apply_verified_corrections(content, manifest, pdf_dir)
        figures.append(review)
    supplied = json.loads(content)
    files = defaultdict(dict)
    for entry in supplied["pages"]:
        files[entry["source_file"]][entry["pdf_page"]] = entry
    audit, totals, continuations, hashes = [], Counter(), [], {}
    for filename, rows in files.items():
        if filename != Path(filename).name:
            raise ValueError("Expected PDF filename")
        path = pdf_dir/filename
        hashes[filename] = sha256_file(path)
        with pymupdf.open(path) as doc:
            font_cache = {}
            for n, entry in sorted(rows.items()):
                if not 1<=n<=len(doc):
                    raise ValueError(f"Invalid physical page {filename} {n}")
                declared = (entry.get("provenance") or {}).get("source_sha256")
                if declared and declared != hashes[filename]:
                    raise ValueError(f"Source file changed: {filename}")
                if entry.get("blocks") or entry.get("page_role") in {"cover","navigation","toc"}:
                    continue
                page = doc[n-1]
                source = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]
                entry["text"], counts = recover_inline(entry["text"], source, verified_fonts(page, font_cache))
                if any(counts.values()):
                    audit.append({"source_file":filename,"pdf_page":n, **counts})
                    totals.update(counts)
            for n, entry in sorted(rows.items()):
                previous=rows.get(n-1)
                if not previous or entry.get("blocks") or previous.get("blocks") or not entry.get("section_path"):
                    continue
                if entry["section_path"] != previous.get("section_path") or "|" not in previous.get("text",""):
                    continue
                opening = (entry.get("text") or "").lstrip().split("\n\n",1)[0]
                if not MODEL_LIST.fullmatch("".join(opening.split())):
                    continue
                value = split_row(doc[n-2],doc[n-1])
                if value:
                    label, models, condition = value
                    previous["text"] += f"\n\n[표 계속] {label} 항목의 조건이 다음 PDF {n}쪽에 이어집니다."
                    entry["text"] = f"[이전 PDF {n-1}쪽 표의 계속] {label}\n{models} · {condition}\n\n" + entry["text"]
                    continuations.append({"source_file":filename,"pages":[n-1,n],"label":label,"condition":condition})
    changed = []
    for page in supplied["pages"]:
        original_page=parent[page["source_file"],page["pdf_page"]]
        if page.get("text")==original_page.get("text"):
            continue
        fingerprint=digest(original_page["text"])
        meta = dict(page.get("import_metadata") or {})
        meta["prior_to_layout_repair"]=original_page.get("provenance")
        page["import_metadata"]=meta
        page["provenance"]={"source_sha256":hashes[page["source_file"]],"parent_content_sha256":fingerprint}
        changed.append({"source_file":page["source_file"],"pdf_page":page["pdf_page"],"before":fingerprint,"after":digest(page["text"])})
    report={"source_pdfs":hashes,"total_pages":len(parent),"changed_pages":changed,"counts":dict(totals),
            "page_edits":audit,"continued_rows":continuations,"figure_reviews":figures}
    return json.dumps(supplied,ensure_ascii=False,separators=(",",":")), report


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("report",type=Path)
    parser.add_argument("--pdf-dir",type=Path,required=True)
    parser.add_argument("--review",type=Path,action="append",default=[])
    args=parser.parse_args()
    value, report=repair(args.input.read_text(),args.pdf_dir,[json.loads(p.read_text()) for p in args.review])
    with args.output.open("x") as out: out.write(value+"\n")
    with args.report.open("x") as out: json.dump(report,out,ensure_ascii=False,indent=2)
