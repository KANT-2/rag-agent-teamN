"""파싱 비교 채점: parse_compare.py 결과(JSON)를 원본 대조 Gold(gold_cases.csv)와 사례 단위로 비교한다.

    python scripts/experiments/parse_score.py <runs 폴더> <gold_cases.csv> <comparison.csv>

판정
- PASS: 기대 그대로
- PARTIAL: 표에서 행 이름과 값은 같은 줄에 있으나 열 제목과의 연결이 없음(평문 표)
- FAIL: 텍스트 없음·순서 틀림·모델 범위 누락
- MIX: 모델 범위에 다른 모델이 섞임 (실격 지표로 따로 센다)
비교는 공백·Markdown 표시(**, <br>, <sup>, 역슬래시)를 지운 문자열로 한다.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

PARSERS = {"A": "pymupdf", "B": "pdfplumber", "C": "pymupdf4llm", "D": "layout"}


def norm(text: str) -> str:
    text = re.sub(r"</?(sup|sub|mark|br)\s*/?>", "", text or "")
    return re.sub(r"\s+", "", text.replace("**", "").replace("\\", "").replace("`", ""))


def contains(page: dict, phrases: list[str]) -> tuple[str, str]:
    body = norm(page["text"])
    missing = [p for p in phrases if norm(p) not in body]
    return ("PASS", "") if not missing else ("FAIL", "없음: " + " | ".join(missing))


def order(page: dict, phrases: list[str]) -> tuple[str, str]:
    body = norm(page["text"])
    pos = [body.find(norm(p)) for p in phrases]
    if -1 in pos:
        return "FAIL", "없음: " + " | ".join(p for p, i in zip(phrases, pos) if i < 0)
    bad = [f"{phrases[i]} > {phrases[i + 1]}" for i in range(len(pos) - 1) if pos[i] > pos[i + 1]]
    return ("PASS", "") if not bad else ("FAIL", "순서 바뀜: " + " | ".join(bad))


def scope(page: dict, phrase: str, expected: set[str]) -> tuple[str, str]:
    for seg in page["segments"]:
        if norm(phrase) in norm(seg["text"]):
            got = set(seg["models"])
            extra, missing = sorted(got - expected), sorted(expected - got)
            detail = f"basis={seg['basis']} 섞임={extra} 누락={missing}"
            return ("PASS" if not extra and not missing else "MIX" if extra else "FAIL"), detail
    return "FAIL", "문구가 든 조각 없음"


def forbid(page: dict, sets: list[set[str]]) -> tuple[str, str]:
    bad = [seg for seg in page["segments"] if seg["basis"] == "explicit" and set(seg["models"]) in sets]
    return ("PASS", "") if not bad else ("FAIL", "부분 모델 조각: " + " | ".join(
        f"{'/'.join(s['models'])}: {s['text'][:40]!r}" for s in bad))


def _md_tables(text: str) -> list[list[list[str]]]:
    tables, current = [], []
    for line in text.split("\n"):
        if line.strip().startswith("|"):
            cells = [c for c in line.strip().strip("|").split("|")]
            if not all(re.fullmatch(r"\s*:?-{3,}:?\s*", c) for c in cells):
                current.append(cells)
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


def cell(page: dict, spec: str) -> tuple[str, str]:
    row_key, header, value = (norm(x) for x in spec.split("::"))
    text = page["text"]
    # D(layout): '열 제목: 값' 줄을 가진 표 행 블록
    for block in re.split(r"\n\s*\n", text):
        flat = norm(block)
        if row_key in flat and (f"{header}:{value}" in flat if header else value in flat) and ":" in block:
            if not header or any(norm(line).startswith(f"{header}:") for line in block.split("\n")):
                return "PASS", "표 행 블록(열 제목: 값)"
    # C(pymupdf4llm): Markdown 표, 머리행의 열 위치로 연결
    for table in _md_tables(text):
        head = [norm(c) for c in table[0]]
        for cells in table:
            flat = [norm(c) for c in cells]
            if any(row_key in c for c in flat):
                for j, c in enumerate(flat):
                    if value in c and (not header or (j < len(head) and header in head[j])):
                        return "PASS", "Markdown 표(머리행 열 위치)"
    lines = [norm(line) for line in text.split("\n")]
    if any(row_key in line and value in line for line in lines):
        return "PARTIAL", "같은 줄에 행 이름·값(열 제목 연결 없음)"
    return "FAIL", "행 이름과 값이 같은 줄·블록에 없음"


def label(page: dict, printed: str, phrase: str) -> tuple[str, str]:
    if page["printed_page"] != printed:
        return "FAIL", f"인쇄 쪽 {page['printed_page']} ≠ {printed}"
    if phrase and norm(phrase) not in norm(page["text"]):
        return "FAIL", "이 PDF 쪽에 문구 없음"
    return "PASS", f"pdf_page={page['pdf_page']} printed={page['printed_page']}"


def score(case: dict, page: dict) -> tuple[str, str]:
    check = case["check"]
    if check == "contains":
        return contains(page, case["expected_text"].split(" || "))
    if check == "order":
        return order(page, case["expected_order"].split(" >> "))
    if check == "scope":
        return scope(page, case["expected_text"], set(case["expected_model_scope"].split("/")))
    if check == "forbid":
        return forbid(page, [set(s.split("/")) for s in case["expected_model_scope"].split(" || ")])
    if check == "cell":
        return cell(page, case["expected_header_value"])
    if check == "label":
        return label(page, case["printed_page"], case["expected_text"])
    raise ValueError(check)


def main() -> None:
    runs, gold, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    cases = list(csv.DictReader(gold.open(encoding="utf-8-sig")))
    loaded = {}
    for key, parser in PARSERS.items():
        for doc in {c["source_file"] for c in cases}:
            path = runs / f"{parser}__{Path(doc).stem}.json"
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                assert all(data["sha256"] == c["file_sha256"] for c in cases if c["source_file"] == doc), "PDF 해시 불일치"
                loaded[(key, doc)] = {p["pdf_page"]: p for p in data["pages"]}
    rows = []
    for case in cases:
        row = {k: case[k] for k in ("case_id", "source_file", "pdf_page", "printed_page", "kind", "check", "note")}
        for key, parser in PARSERS.items():
            pages = loaded.get((key, case["source_file"]))
            verdict, detail = ("N/A", "결과 없음") if pages is None else score(case, pages[int(case["pdf_page"])])
            row[f"{key}_{parser}"], row[f"{key}_detail"] = verdict, detail
        rows.append(row)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    kinds = sorted({r["kind"] for r in rows})
    print("kind".ljust(8), *(f"{k}_{p}".ljust(16) for k, p in PARSERS.items()))
    for kind in kinds + ["전체"]:
        sub = [r for r in rows if kind in ("전체", r["kind"])]
        cells = []
        for key, parser in PARSERS.items():
            col = [r[f"{key}_{parser}"] for r in sub]
            cells.append(f"{col.count('PASS')}/{len(col)} P{col.count('PARTIAL')} X{col.count('MIX')}".ljust(16))
        print(kind.ljust(8), *cells)


if __name__ == "__main__":
    main()
