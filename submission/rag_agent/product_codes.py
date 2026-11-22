"""질문 문장에서 제품 모델 코드를 찾는다.

Runner 는 모델 코드를 따로 보내지 않고 질문 안에 넣어 보낸다 (공지 621 4번).
한 질문에 모델이 2개 이상 나올 수 있다.
"""

import re
from dataclasses import dataclass, field

from .config import TARGET_MODELS

# DCP-T830DW, MFC L2805DW, mfc-l2805dw 처럼 하이픈·공백·대소문자가 달라도 잡는다.
# 한글은 \w 로 취급돼서 \b 를 쓰면 "MFC-L2805DW의" 를 놓친다 → 영문·숫자만 경계로 본다.
_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])(DCP|MFC|HL)[\s\-_]?([A-Z]?\d{3,4}[A-Z]*)(?![A-Za-z0-9])",
    re.IGNORECASE,
)


@dataclass
class DetectedModels:
    targets: list[str] = field(default_factory=list)  # 대상 10종 (질문에 나온 순서)
    others: list[str] = field(default_factory=list)  # 대상이 아닌 형제 모델 등

    @property
    def document_ids(self) -> list[str]:
        """대상 모델이 속한 설명서 ID (중복 없이, 나온 순서대로)."""
        ids: list[str] = []
        for code in self.targets:
            doc_id = TARGET_MODELS[code]
            if doc_id not in ids:
                ids.append(doc_id)
        return ids


def detect_models(question: str) -> DetectedModels:
    found = DetectedModels()
    for prefix, rest in _CODE_RE.findall(question or ""):
        code = f"{prefix.upper()}-{rest.upper()}"
        bucket = found.targets if code in TARGET_MODELS else found.others
        if code not in bucket:
            bucket.append(code)
    return found
