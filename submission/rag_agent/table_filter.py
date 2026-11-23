"""표 행 걸러내기 (EXP-002 A1).

설명서 사양표는 한 칸에 여러 모델의 값이 이렇게 나란히 있다.

    소비 전력 피크 약 920 W
    (평균) 인쇄 • (모델A/모델B)
    25 °C에서 약 440 W
    • (모델C/모델D/모델E)
    25 °C에서 약 470 W

질문 모델이 괄호 목록에 없는 "• (…)" 줄과 바로 뒤의 값 줄을 지워서, 다른 모델의 값이
LLM 에게 "방해 정보"로 보이지 않게 한다 (Shi et al., 2023). 행 이름(• 앞부분)은 남긴다.
값 줄 판단은 보수적으로: 숫자·괄호·"약/최대/최소" 로 시작하는 줄만 (한글 행 이름은 지우지 않음).
"""

import re

_COND = re.compile(r"•\s*\(([^()]*)\)")
_CODE = re.compile(r"(?:DCP|MFC|HL)-[A-Z]?\d{3,4}[A-Z]*")
_VALUE_START = re.compile(r"^(\(|\d|약|최대|최소|[-–~])")


def _looks_like_value(line: str) -> bool:
    # 한글로 시작하는 줄은 다음 행 이름(예: "무게 10 kg")일 수 있으므로 값으로 보지 않는다
    s = line.strip()
    return bool(s) and bool(_VALUE_START.match(s))


def filter_rows(text: str, models: list[str]) -> tuple[str, int]:
    """(걸러낸 본문, 지운 줄 수). 질문 모델이 없으면 그대로 돌려준다."""
    if not models:
        return text, 0
    wanted = set(models)
    out: list[str] = []
    removed = 0
    skipping = False
    for line in text.split("\n"):
        m = _COND.search(line)
        if m:
            codes = set(_CODE.findall(m.group(1).replace(" ", "")))
            if codes and not (codes & wanted):
                label = line[: m.start()].strip()
                if label:
                    out.append(label)
                removed += 1
                skipping = True
                continue
            skipping = False
            out.append(line)
            continue
        if skipping and _looks_like_value(line):
            removed += 1
            continue
        skipping = False
        out.append(line)
    return "\n".join(out), removed
