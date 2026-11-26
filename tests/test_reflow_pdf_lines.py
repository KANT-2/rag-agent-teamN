from pathlib import Path

import pymupdf
import pytest

from scripts.reflow_pdf_lines import (
    Boundary,
    Line,
    Spacing,
    compact,
    original_lines,
    reflow_block,
)


def boundary(left, right, *, bullet=False):
    first = Line(left, (10, 20, 90, 30), compact(left))
    second = Line(
        right, (15, 20, 90, 30) if bullet else (10, 32, 65, 42), compact(right)
    )
    return Boundary(first, second, bullet, 0)


def test_wrap_joins_only_the_word_inside_a_table_cell():
    spacing = Spacing(["문서를 인쇄합니다.", "용지 걸림을 확인합니다."])
    block = {
        "kind": "table_row",
        "text": "열 1: 문서를 인쇄합니\n다.\n열 2: 용지 걸림",
        "bbox": [0, 0, 100, 100],
    }
    fixed, changes = reflow_block(block, [boundary("문서를 인쇄합니", "다.")], spacing)
    assert fixed == "열 1: 문서를 인쇄합니다.\n열 2: 용지 걸림"
    assert len(changes) == 1
    assert reflow_block({**block, "text": fixed}, [], spacing) == (fixed, [])


def test_separate_cells_lists_and_next_instructions_remain_separate():
    spacing = Spacing(["검색된 문구의 원문"])
    block = {
        "kind": "paragraph",
        "text": "•\n용지 종류를 확인합니다.\n2. OK를 누릅니다.",
    }
    fixed, _ = reflow_block(
        block, [boundary("•", "용지 종류를 확인합니다.", bullet=True)], spacing
    )
    assert fixed == "• 용지 종류를 확인합니다.\n2. OK를 누릅니다."
    other_cell = {
        "kind": "table_row",
        "text": "프린터가 인쇄합니\n다.",
        "bbox": [150, 0, 250, 60],
    }
    assert reflow_block(
        other_cell, [boundary("프린터가 인쇄합니", "다.")], spacing
    ) == (other_cell["text"], [])


def test_actual_specification_preserves_column_break_and_rejoins_ink_on_feed_roller():
    pdf_path = Path(__file__).resolve().parents[1] / "data/pdfs/inkjet_dcpt830dw.pdf"
    if not pdf_path.exists():
        pytest.skip("Original manual is not installed")
    with pymupdf.open(pdf_path) as pdf:
        boundaries, lines = original_lines(pdf[341])
    assert any("잉크가 묻어" in pair.left.text for pair in boundaries)
    text = "열 1: 양면 인쇄 사용 시 용지가 걸립니\n다.\n열 2: 양면 인쇄 중에 용지 걸림이 자주 발생하는 경우 용지 급지 롤러에 잉크가 묻어\n있을 수 있습니다. 용지 급지 롤러를 청소하십시오."
    output, changes = reflow_block(
        {"kind": "table_row", "text": text}, boundaries, Spacing(lines)
    )
    assert "걸립니다.\n열 2:" in output and "잉크가 묻어 있을 수 있습니다" in output
    assert len(changes) == 2
