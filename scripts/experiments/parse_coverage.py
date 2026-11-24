"""전체 문서 자동 지표: 텍스트 누락·중복 (사람 확인 없이 계산, Gold 와 분리해서 본다).

    python scripts/experiments/parse_coverage.py <runs 폴더>

기준: PDF 문자 레이어를 그대로 읽은 A(pymupdf)의 줄(공백 제거 8자 이상).
- 누락: 그 줄이 같은 PDF 쪽의 다른 파서 본문에 없음 (공백·Markdown 표시·글머리표·점선 제거 후 비교)
- 중복: A 에서 한 번 나온 줄이 다른 파서 본문에 두 번 이상 나옴
※ 표 셀을 다른 순서로 이어 붙이면 내용이 있어도 '누락'으로 셀 수 있다 (상한 추정치). 실제 누락은 쪽을 열어 확인한다.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parse_score import PARSERS  # noqa: E402
from parse_score import norm as _norm  # noqa: E402


def norm(text: str) -> str:
    """줄 비교용: 글머리표·목록 기호·점선·표 구분자 차이는 무시한다 (Markdown 변환이 '•'를 '-'로 바꾸는 등)."""
    return re.sub(r"[•\-.|#>*_]", "", _norm(text))


DOCS = ["inkjet_dcpt830dw", "laser_dcpl2508dw"]


def main() -> None:
    runs = Path(sys.argv[1])
    base = {doc: json.loads((runs / f"pymupdf__{doc}.json").read_text(encoding="utf-8")) for doc in DOCS}
    print("doc | parser | 기준 줄 | 누락 줄 | 누락률 | 누락 많은 쪽(pdf_page:줄수) | 중복 줄 | 시간(s) | 쪽당 ms")
    for doc in DOCS:
        ref = {p["pdf_page"]: [norm(x) for x in p["text"].split("\n") if len(norm(x)) >= 8] for p in base[doc]["pages"]}
        total = sum(len(v) for v in ref.values())
        for key, parser in PARSERS.items():
            path = runs / f"{parser}__{doc}.json"
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            missing, dup = Counter(), 0
            for page in data["pages"]:
                body = norm(page["text"])
                lines = ref[page["pdf_page"]]
                once = [x for x, n in Counter(lines).items() if n == 1]
                missing[page["pdf_page"]] = sum(1 for x in lines if x not in body)
                dup += sum(1 for x in once if body.count(x) >= 2)
            lost = sum(missing.values())
            worst = ", ".join(f"{p}:{n}" for p, n in missing.most_common(5) if n)
            ms = data["seconds"] * 1000 / data["page_count"]
            print(f"{doc} | {key}_{parser} | {total} | {lost} | {lost / total:.2%} | {worst} | {dup} | "
                  f"{data['seconds']} | {ms:.1f}")


if __name__ == "__main__":
    main()
