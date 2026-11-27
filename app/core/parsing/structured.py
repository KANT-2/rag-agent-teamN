"""페이지의 의미 블록을 검색용 본문으로 만든다. 원본 텍스트는 raw_text에 보존한다."""
from __future__ import annotations

import re

from app.core.parsing.models_detect import find_models
from app.schemas.models import ContentBlock, TableData


def block_text(block: ContentBlock) -> str:
    condition = "적용 조건: " + "; ".join(block.conditions) + "\n" if block.conditions else ""
    return condition + block.text.strip()


def render_blocks(blocks: list[ContentBlock]) -> str:
    return "\n\n".join(block_text(block) for block in blocks)


def content_kind(text: str) -> str:
    if re.match(r"^(?:경고|주의|중요)(?:\s|[:：]|$)", text):
        return "warning"
    if re.match(r"^\s*(?:\d+|[a-zA-Z])[.)]\s", text):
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


# auto는 확실한 열 이름만 사용한다. 알 수 없는 첫 행은 데이터로 보존한다.
_COLUMN_LABELS = {
    "model", "models", "item", "name", "type", "value", "description", "yield", "code",
    "quantity", "unit", "size", "weight", "thickness", "format",
    "모델", "적용모델", "관련모델", "적용가능한모델", "항목", "품목", "이름", "종류", "값",
    "내용", "설명", "용도", "코드", "오류코드", "문제및권장해결방법", "단위", "매수",
    "용지유형", "용지종류", "용지크기", "문서크기", "무게", "두께",
}


def _column_name(value: str | None) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def known_column_headers(names: list[str | None]) -> bool:
    return (any(bool(str(name or "").strip()) for name in names)
            and all(_column_name(name) in _COLUMN_LABELS for name in names if name))


def table_blocks(table: TableData, pdf_page: int, table_index: int, *,
                 header_mode: str = "auto", inherited_models: list[str] | None = None) -> list[ContentBlock]:
    """표의 첫 데이터 행을 헤더로 잃지 않고 행별 본문으로 변환한다.

    external은 PDF에 별도로 있는 헤더다. 내부 첫 행은 명시적 first_row 또는
    알려진 열 이름일 때만 헤더로 소비한다. none/불명확한 표는 열 번호로 모든 행을 남긴다.
    """
    if not table.rows:
        return []
    first = table.rows[0]
    names = table.headers or first
    recognized = table.detection == "paired_rules" or known_column_headers(names)
    use_header = header_mode == "first_row" or (
        header_mode == "auto" and (table.header_external or recognized))
    if use_header:
        headers = [str(cell or "").replace("\n", " ").strip() or f"열 {i + 1}"
                   for i, cell in enumerate(names)]
        rows = table.rows if table.header_external else table.rows[1:]
    else:
        headers = []
        rows = table.rows
    out = []
    visual = {(c.row, c.column) for c in table.visual_cells}
    for row_number, row in enumerate(rows, start=len(table.rows) - len(rows)):
        values = [(headers[i] if i < len(headers) else f"열 {i + 1}", str(cell or "").strip())
                  for i, cell in enumerate(row)]
        for i, (label, value) in enumerate(values):
            if not value and (row_number, i) in visual:
                values[i] = label, f"[그림 · PDF {pdf_page}쪽]"
        text = "\n".join(f"{name}: {value}" for name, value in values if value)
        if not text:
            continue
        models = list(dict.fromkeys(model for name, value in values
                                    if "모델" in name or "model" in name.lower()
                                    for model in find_models(value)))
        out.append(ContentBlock(kind="table_row", text=text, bbox=tuple(table.bbox),
                                group_id=f"table-{pdf_page}-{table_index}",
                                applicable_models=models or inherited_models))
    return out
