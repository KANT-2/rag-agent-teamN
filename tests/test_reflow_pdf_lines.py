from pathlib import Path

import pymupdf
import pytest

from scripts.reflow_pdf_lines import (
    Boundary,
    Line,
    PhysicalCell,
    Spacing,
    compact,
    match_table_cells,
    original_lines,
    reflow_block,
    reflow_cells,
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


def test_numbered_step_continues_at_the_text_indent_in_the_original_pdf():
    path = Path(__file__).resolve().parents[1] / "data/pdfs/laser_dcpl2508dw.pdf"
    if not path.exists():
        pytest.skip("Original manual is not installed")
    with pymupdf.open(path) as pdf:
        pairs, words = original_lines(pdf[129])
    (pair,) = [
        p for p in pairs if p.layout == "hanging_indent" and "날짜 형" in p.left.text
    ]
    body = pair.left.text + "\n" + pair.right.text
    fixed, changes = reflow_block(
        {"kind": "procedure", "text": body + "\n7. 다음 단계"},
        [pair],
        Spacing(words + ["형식을"]),
    )
    assert "날짜 형식을 선택하십시오.\n7. 다음 단계" in fixed
    assert len(changes) == 1


def test_repeated_table_action_resolves_by_full_row_in_an_original_manual():
    path = Path(__file__).resolve().parents[1] / "data/pdfs/inkjet_dcpt830dw.pdf"
    if not path.exists():
        pytest.skip("Original manual is not installed")
    with pymupdf.open(path) as pdf:
        page = pdf[301]
        (table,) = page.find_tables(paths=page.get_drawings(), use_layout=False).tables
        box = tuple(table.bbox)
        first = "열 2: 지원되지 않는 USB 장치 또는 USB 플래시 드라이브가 USB 다이렉트 인터페이스\n에 연결되어 있습니다."
        second = "열 2: 파손된 장치가 USB 다이렉트 인터페이스\n에 연결되어 있습니다."
        action = "열 3: USB 다이렉트 인터페이스에서 장치를 분\n리하십시오."
        blocks = [
            {"kind": "table_row", "bbox": box, "text": first + "\n" + action},
            {
                "kind": "table_row",
                "bbox": box,
                "text": second + "\n" + action + " 제품을 껐다가 다시 켜십시오.",
            },
            {"kind": "table_row", "bbox": box, "text": "열 2: 다른 원인\n" + action},
        ]
        matched = match_table_cells(page, blocks)
    assert set(matched) == {0, 1}
    spacing = Spacing(["분리하십시오", "인터페이스에"])
    coordinates = []
    for n in range(2):
        fixed, changes = reflow_cells(blocks[n]["text"], matched[n], spacing)
        assert "\n열 3: USB 다이렉트 인터페이스에서 장치를 분리하십시오." in fixed
        (change,) = [r for r in changes if r["column"] == 3]
        coordinates.append(change["bbox_left"][1])
        assert reflow_cells(fixed, matched[n], spacing) == (fixed, [])
    assert coordinates[0] < coordinates[1]


def test_a_menu_label_wrapped_across_three_lines_is_corrected_in_one_pass():
    lines = ["[사서함", "비밀", "번호]", "[별도 항목]"]
    cell = PhysicalCell(
        compact("".join(lines)),
        {
            len(compact("".join(lines[:i]))): boundary(lines[i - 1], lines[i])
            for i in range(1, len(lines))
        },
    )
    spacing = Spacing(["사서함 비밀번호"])
    found, changes = reflow_cells("열 1: " + "\n".join(lines), {0: cell}, spacing)
    assert found == "열 1: [사서함 비밀번호]\n[별도 항목]"
    assert len(changes) == 2 and reflow_cells(found, {0: cell}, spacing) == (found, [])
