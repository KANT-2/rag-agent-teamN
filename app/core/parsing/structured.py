"""페이지의 의미 블록을 검색용 본문으로 만든다. 원본 텍스트는 raw_text에 보존한다."""
from __future__ import annotations

import re

from app.schemas.models import ContentBlock


def block_text(block: ContentBlock) -> str:
    condition = "적용 조건: " + "; ".join(block.conditions) + "\n" if block.conditions else ""
    return condition + block.text.strip()


def render_blocks(blocks: list[ContentBlock]) -> str:
    return "\n\n".join(block_text(block) for block in blocks)


def content_kind(text: str) -> str:
    if re.match(r"^(?:경고|주의|중요)(?:\s|[:：]|$)", text):
        return "warning"
    if re.match(r"^\s*\d+[.)]\s", text):
        return "procedure"
    return "paragraph"


def group_procedures(blocks: list[ContentBlock]) -> list[ContentBlock]:
    """연속한 번호 절차만 합친다. 모델 헤더·표·조건을 넘어서 합치지 않는다."""
    out: list[ContentBlock] = []
    for block in blocks:
        previous = out[-1] if out else None
        if (previous and previous.kind == block.kind == "procedure"
                and previous.applicable_models == block.applicable_models
                and previous.conditions == block.conditions
                and previous.section_path == block.section_path):
            bbox = None
            if previous.bbox and block.bbox:
                a, b = previous.bbox, block.bbox
                bbox = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
            out[-1] = previous.model_copy(update={"text": previous.text + "\n" + block.text, "bbox": bbox})
        else:
            out.append(block)
    return out
