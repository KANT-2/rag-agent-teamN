import json
from types import SimpleNamespace

import pymupdf
import pytest

from app.core.parsing.structured import render_blocks
from app.operators.structured_parse_ops import ManualPages, ManualParseParams, manual_parse
from scripts.reparse_manual_structure import (
    PageSource,
    attach_visual_readings,
    cell_values,
    document_rows,
    grids,
    illustrated_options,
    reparse,
    reviewed_blocks,
    table_grid,
)


def test_scopes_do_not_absorb_following_text_or_drop_an_instruction():
    source = "# Read before printing\nOne prerequisite.\n\n## 중요\n\n전원을 끄십시오.\n\n1. Open the cover.\n2. Close it.\n\n[그림: 뚜껑 위치]\nOrdinary text."
    blocks = reviewed_blocks(source)
    assert [(b.kind, b.text) for b in blocks] == [
        ("heading", "# Read before printing"),
        ("paragraph", "One prerequisite."),
        ("warning", "## 중요\n\n전원을 끄십시오."),
        ("procedure", "1. Open the cover."),
        ("procedure", "2. Close it."),
        ("figure", "[그림: 뚜껑 위치]"),
        ("paragraph", "Ordinary text."),
    ]


def test_original_pdf_grid_protects_each_value_and_survives_manual_parse(lab_env):
    path = lab_env / "data/pdfs" / "example-grid.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y in (85, 115, 145, 175):
            page.draw_line((55, y), (380, y))
        for x in (55, 200, 380):
            page.draw_line((x, 85), (x, 175))
        for i, (label, value) in enumerate(
            [("Model", "Value"), ("First model", "128 MB"), ("Second model", "256 MB")]
        ):
            page.insert_text((66, 106 + 30 * i), label)
            page.insert_text((212, 106 + 30 * i), value)
        page.insert_text((60, 212), "Always reset the counter after replacing the part.")
        pdf.save(path)
    original = {
        "pages": [
            {
                "source_file": path.name,
                "pdf_page": 1,
                "section_path": ["Parts"],
                "text": "# Capacity\n\n| Model | Value |\n| --- | --- |\n| First model | 128 MB |\n| Second model | 256 MB |",
            }
        ]
    }
    content, report = reparse(json.dumps(original), path.parent)
    pages = ManualPages.model_validate_json(content).pages
    assert len(pages) == 1 and report["documents"][path.name]["table_grids"] == 1
    structured = pages[0]
    geometry = structured.import_metadata["pdf_structure"]["tables"][0]
    assert geometry["column_headers"] == {"0": "Model", "1": "Value"}
    assert [r["cells"][1]["text"] for r in geometry["rows"]] == ["Value", "128 MB", "256 MB"]
    row = geometry["rows"][1]
    block = structured.blocks[row["block_index"]]
    assert block.kind == "table_row" and "First model | 128 MB" in block.text and "256 MB" not in block.text
    assert tuple(row["bbox"]) == block.bbox
    assert "Always reset the counter" in render_blocks(structured.blocks)
    _, loaded = manual_parse(path, ManualParseParams(content=content, missing_pages="error"))
    assert loaded[0].blocks == structured.blocks
    assert loaded[0].parsing_provenance.blocks_sha256
    assert "128 MB" in loaded[0].raw_text
    original["pages"][0]["provenance"] = {"source_sha256": "0" * 64}
    with pytest.raises(ValueError, match="fingerprint"):
        reparse(json.dumps(original), path.parent)


def test_merged_cell_applies_only_while_its_physical_rectangle_continues():
    shapes = [
        [(10, 10, 100, 50), (100, 10, 200, 30)],
        [None, (100, 30, 200, 50)],
        [(10, 50, 100, 70), (100, 50, 200, 70)],
    ]
    data = [["Paper size", "A4"], [None, "Letter"], ["Memory size", "128 MB"]]
    table = SimpleNamespace(
        rows=[SimpleNamespace(cells=c) for c in shapes],
        bbox=(10, 10, 200, 70),
        extract=lambda: data,
        header=SimpleNamespace(names=data[0], external=False),
    )
    grid = table_grid(table, SimpleNamespace(read_cell=lambda value, _rect: {"text": value}), "table")
    assert not grid["column_headers"]
    assert [[(c["text"], c["origin_row"]) for c in row["cells"]] for row in grid["rows"]] == [
        [("Paper size", 0), ("A4", 0)],
        [("Paper size", 0), ("Letter", 1)],
        [("Memory size", 2), ("128 MB", 2)],
    ]
    table.header = SimpleNamespace(names=["Group", "specifications"], external=True, bbox=(10, 0, 200, 10))
    source = SimpleNamespace(read_cell=lambda value, _rect: {"text": value})
    grid = table_grid(table, source, "table", reviewed_rows=[["model", "value"]])
    assert grid["column_headers"] == {}
    assert grid["unconfirmed_external_header"]["names"] == ["Group", "specifications"]
    grid = table_grid(table, source, "table", reviewed_rows=[["group", "specifications"]])
    assert grid["column_headers"] == {"0": "Group", "1": "specifications"}


def test_guide_banner_and_tiny_drawing_cannot_borrow_a_transcribed_table():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for x, width, labels in [(60, 340, ("Logo", "Quick setup")), (60, 48, ("Ma", "x"))]:
            y = 60 if width == 340 else 180
            for offset in (0, 1):
                page.draw_line((x, y + 24 * offset), (x + width, y + 24 * offset))
            for offset in (0, 0.5, 1):
                page.draw_line((x + width * offset, y), (x + width * offset, y + 24))
            for col, label in enumerate(labels):
                page.insert_text((x + 2 + col * width / 2, y + 16), label, fontsize=8)
        source = PageSource(page, {})
        found, skipped = grids(page, source, "QSG-example.pdf", "| Model | Capacity |")
        assert not found
        assert {r["reason"] for r in skipped} == {
            "guide_grid_not_aligned_to_transcribed_rows",
            "small_drawing_or_label",
        }


def test_cell_readers_keep_auditable_disagreements():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((80, 90), "128 MB")
        source = PageSource(page, {})
        checked = source.read_cell("256 MB", (65, 65, 175, 105))
        assert checked == {
            "text": "128 MB",
            "reading": "glyph_centers",
            "grid_reading": "256 MB",
            "box_reading": "128 MB",
        }


def test_open_illustrated_rows_use_the_rules_and_bind_captions_to_matching_cells():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for x0, x1, name in [(60, 170, "Option"), (173, 340, "Description")]:
            page.draw_rect((x0, 75, x1, 95), color=None, fill=(0.8, 0.8, 0.9))
            page.insert_text((x0 + 5, 90), name)
            page.draw_line((x0, 145), (x1, 145))
        page.insert_text((65, 120), "2 per page")
        page.draw_circle((235, 120), 10)
        detected = SimpleNamespace(bbox=(60, 75, 340, 95), rows=[object()])
        grid = illustrated_options(PageSource(page, {}), detected, "options")
        header, row = grid["rows"]
        assert [c["text"] for c in header["cells"]] == ["Option", "Description"]
        assert row["cells"][0]["text"] == "2 per page"
        assert row["empty_cells"][0]["graphic_candidates"] == ["vector"]
        review = {
            "label": "2 per page",
            "column": 1,
            "bbox": row["empty_cells"][0]["bbox"],
            "caption": "A circle.",
        }
        attach_visual_readings([grid], [review], "example.pdf", 1)
        assert row["empty_cells"][0]["visual_transcription"] == "A circle."
        with pytest.raises(ValueError, match="no longer matches"):
            attach_visual_readings([grid], [{**review, "label": "4 per page"}], "example.pdf", 1)
    assert cell_values(r"| Option | a \| b | C:\manual |") == ["option", "a|b", r"c:\manual"]


def test_straight_line_print_samples_are_visible_and_an_empty_form_cell_stays_empty():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for x in (70, 90, 110):
            page.draw_line((x, 80), (x + 8, 80), width=2)
        page.draw_rect((150, 60, 225, 105), color=(0, 0, 0), fill=(0.85, 0.85, 0.85))
        source = PageSource(page, {})
        assert source.cell_graphics((55, 60, 130, 105)) == ["printed_marks"]
        assert source.cell_graphics((150, 60, 225, 105)) == []


def test_checked_single_value_row_carries_its_figure_and_repairs_split_markdown():
    table = SimpleNamespace(
        rows=[SimpleNamespace(cells=[(10, 10, 100, 40), (100, 10, 200, 40)])],
        bbox=(10, 10, 200, 40),
        extract=lambda: [["USB drive", ""]],
        header=SimpleNamespace(names=["USB drive", ""], external=False),
    )
    source = SimpleNamespace(
        read_cell=lambda value, _rect: {"text": value}, cell_graphics=lambda _r: ["image"]
    )
    assert table_grid(table, source, "media") is None
    grid = table_grid(table, source, "media", visually_checked=True)
    attach_visual_readings(
        [grid],
        [{"label": "USB drive", "column": 1, "bbox": [100, 10, 200, 40], "caption": "USB plug."}],
        "example.pdf",
        1,
    )
    blocks = reviewed_blocks("|USB dr|ive|")
    document_rows(blocks, [grid], ["reviewed_text"])
    assert len(blocks) == 1 and "| USB drive |" in blocks[0].text and "USB plug." in blocks[0].text
    assert grid["rows"][0]["reviewed_markup_repair"]["before"] == "|USB dr|ive|"
