"""Brother 모델명 탐지 및 정규화.

매뉴얼 표기 예
- 표지:            "DCP-T530DW\\nDCP-T535DW ..."          → 문서 전체 지원 모델
- 블록 안내:        ">> DCP-T530DW/DCP-T535DW"           → 이후 나오는 모델별 절차 목차 (네비게이션)
- 블록 헤더:        "DCP-T530DW/DCP-T535DW/..." (한 줄 전체가 모델명)  → 아래 절차가 이 모델들에만 적용
- 인라인 조건:      "(DCP-T830DW/MFC-T930DW) 출력 용지함..."  → 해당 문장만 특정 모델

정규식으로 "모델명처럼 생긴 것"을 찾는다. 이 정규식은 대회 대상 모델 목록을 가정하지 않는다.
"""
from __future__ import annotations

import re

# 예: DCP-T530DW, MFC-T935DW, HL-L2464DW, MFC-L2880DWXL
MODEL_RE = re.compile(r"\b(?:DCP|MFC|HL)-?[A-Z]\d{3,4}[A-Z]{0,4}\b", re.I)
MODEL_ONLY_LINE_RE = re.compile(
    r"^\s*(?:(?:DCP|MFC|HL)-[A-Z]\d{3,4}[A-Z]{0,4})(?:\s*/\s*(?:DCP|MFC|HL)-[A-Z]\d{3,4}[A-Z]{0,4})*\s*/?\s*$"
)


def normalize_model(m: str) -> str:
    """'mfc l2880dw', 'MFCL2880DW', 'mfc-l2880dw' → 'MFC-L2880DW'."""
    s = re.sub(r"[\s_]", "", m.upper())
    mm = re.match(r"^(DCP|MFC|HL)-?([A-Z]\d{3,4}[A-Z]{0,4})$", s)
    return f"{mm.group(1)}-{mm.group(2)}" if mm else s


def find_models(text: str) -> list[str]:
    """텍스트에 등장하는 모델명 (등장 순서 유지, 중복 제거)."""
    seen: dict[str, None] = {}
    for m in MODEL_RE.findall(text):
        seen.setdefault(normalize_model(m), None)
    return list(seen)


# 질문에서는 하이픈/공백 없이 쓰는 경우가 많다: "mfc l2880dw", "MFCL2880DW", "T830DW"
QUERY_MODEL_RE = re.compile(r"\b(DCP|MFC|HL)[\s\-_]?([A-Z]\d{3,4}[A-Z]{0,4})\b", re.I)


def find_models_in_query(query: str, known_models: list[str] | None = None) -> list[str]:
    found = [f"{a.upper()}-{b.upper()}" for a, b in QUERY_MODEL_RE.findall(query)]
    if known_models:
        # 접두어 없이 'T830DW' 처럼 쓴 경우 알려진 모델 목록과 대조
        for km in known_models:
            suffix = km.split("-", 1)[-1]
            if re.search(rf"(?<![A-Z0-9]){re.escape(suffix)}(?![A-Z0-9])", query, re.I) and km not in found:
                found.append(km)
    return list(dict.fromkeys(found))


def is_model_only_line(line: str) -> bool:
    return bool(MODEL_ONLY_LINE_RE.match(line))
