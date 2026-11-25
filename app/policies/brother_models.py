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

# 모델명 = 계열(DCP|MFC|HL) + 본체. 예: DCP-T530DW, MFC-T935DW, HL-L2464DW, MFC-L2880DWXL
SERIES = r"DCP|MFC|HL"
BODY = r"[A-Z]\d{3,4}[A-Z]{0,4}"
CANONICAL = rf"(?:{SERIES})-{BODY}"  # 매뉴얼 본문의 정식 표기 (하이픈 있음, 대문자)

# 매뉴얼 본문: 하이픈은 있어도 없어도 된다
MODEL_RE = re.compile(rf"(?<![A-Za-z0-9])(?:{SERIES})-?{BODY}(?![A-Za-z0-9])", re.I)
# 한 줄 전체가 모델명 목록인 블록 헤더: "DCP-T530DW/DCP-T535DW/" (줄바꿈된 헤더 앞부분처럼 / 로 끝나도 된다)
MODEL_ONLY_LINE_RE = re.compile(rf"^\s*{CANONICAL}(?:\s*/\s*{CANONICAL})*\s*/?\s*$", re.I)
# 질문: 하이픈 대신 공백·밑줄을 쓰거나 아예 붙여 쓴다 ("mfc l2880dw", "MFCL2880DW")
QUERY_MODEL_RE = re.compile(rf"(?<![A-Za-z0-9])({SERIES})[\s\-_]?({BODY})(?![A-Za-z0-9])", re.I)


def canonical_model(series: str, body: str) -> str:
    return f"{series.upper()}-{body.upper()}"


def normalize_model(m: str) -> str:
    """'mfc l2880dw', 'MFCL2880DW', 'mfc-l2880dw' → 'MFC-L2880DW'. 모델명이 아니면 대문자로만 바꿔 돌려준다."""
    match = QUERY_MODEL_RE.fullmatch(m.strip())
    return canonical_model(*match.groups()) if match else re.sub(r"[\s_]", "", m.upper())


def find_models(text: str) -> list[str]:
    """텍스트에 등장하는 모델명 (등장 순서 유지, 중복 제거)."""
    return list(dict.fromkeys(normalize_model(m) for m in MODEL_RE.findall(text)))


def find_models_in_query(query: str, known_models: list[str] | None = None) -> list[str]:
    found = [canonical_model(series, body) for series, body in QUERY_MODEL_RE.findall(query)]
    if known_models:
        # 접두어 없이 'T830DW' 처럼 쓴 경우 알려진 모델 목록과 대조
        for km in known_models:
            suffix = km.split("-", 1)[-1]
            if re.search(rf"(?<![A-Z0-9]){re.escape(suffix)}(?![A-Z0-9])", query, re.I) and km not in found:
                found.append(km)
    return list(dict.fromkeys(found))


def is_model_only_line(line: str) -> bool:
    return bool(MODEL_ONLY_LINE_RE.match(line))


def model_scope_header(text: str) -> list[str] | None:
    """명시적 모델 헤더만 범위로 읽는다. 목차 링크·표 셀·인라인 언급은 제외한다."""
    header = text.strip()
    if header.startswith((">", "|", "-", "•")):
        return None
    header = re.sub(r"^#{1,6}\s+", "", header)
    # Markdown의 제목/강조 표기만 벗긴다. 문장 속 모델명은 범위 선언이 아니다.
    header = header.strip("*_").strip()
    header = re.sub(r"^(?:관련\s*모델|related\s+models?)\s*[:：]\s*", "", header, flags=re.I)
    header = header.strip("*_").strip()
    return find_models(header) if is_model_only_line(header) else None


def model_scope_markers(text: str) -> list[tuple[int, list[str]]]:
    """원문을 바꾸지 않고 줄 단위 모델 헤더 위치를 반환한다. 줄바꿈된 탐색 링크는 제외한다."""
    lines = text.splitlines(keepends=True)
    markers = []
    offset = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        navigation = line.lstrip().startswith(">")
        models = model_scope_header(line.lstrip().lstrip("> ") if navigation else line)
        consumed = len(line)
        if models is not None:
            while line.rstrip().endswith("/") and i + 1 < len(lines):
                continuation = model_scope_header(lines[i + 1])
                if continuation is None:
                    break
                i += 1
                line = lines[i]
                consumed += len(line)
                models = list(dict.fromkeys([*models, *continuation]))
            if not navigation:
                markers.append((offset, models))
        offset += consumed
        i += 1
    return markers
