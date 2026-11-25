"""Observed source/parse failures: page offset, first table row, model scope and unsafe merging."""
import json

import pymupdf
import pytest

from app.config import ChunkingSpec
from app.core.chunking.stream import build_stream
from app.core.parsing.models_detect import find_models, find_models_in_query, model_scope_header
from app.core.parsing.pymupdf_parser import parse_pdf
from app.core.parsing.structured import content_kind, group_procedures, table_blocks
from app.operators.structured_parse_ops import LayoutParams, ManualParseParams, layout, manual_parse
from app.pipeline.chunk_levels import build_levels
from app.schemas.models import ContentBlock, Document, DocumentPage, TableData


def test_manual_source_paths_use_pdf_pages_and_require_explicit_override(lab_env):
    path = lab_env / "data/pdfs/sample_manual.pdf"
    _, original = parse_pdf(path)
    payload = {"pages": [{"source_file": path.name, "pdf_page": 2, "section_path": ["Previous page"],
                         "blocks": [{"text": "Corrected OCR body", "section_path": ["Wrong block path"]}]}]}
    content = json.dumps(payload)
    _, pages = manual_parse(path, ManualParseParams(content=content))
    assert pages[1].section_path == original[1].section_path
    assert pages[1].blocks[0].section_path == original[1].section_path
    assert pages[1].text == "Corrected OCR body"
    assert pages[1].raw_text == original[1].raw_text
    with pytest.raises(ValueError, match="section_path.*원본 목차"):
        manual_parse(path, ManualParseParams(content=content, section_path_policy="validate"))
    _, pages = manual_parse(path, ManualParseParams(content=content, section_path_policy="manual"))
    assert pages[1].section_path == ["Previous page"]
    assert pages[1].blocks[0].section_path == ["Wrong block path"]


def test_manual_source_policy_keeps_external_sections_when_pdf_has_no_toc(lab_env):
    path = lab_env / "data/pdfs/quick_start.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 60), "Quick start: fill the ink tank.")
        pdf.save(path)
    content = json.dumps({"pages": [{"source_file": path.name, "pdf_page": 1, "section_path": ["Quick start"],
                                    "text": "Corrected quick start text."}]})
    _, pages = manual_parse(path, ManualParseParams(content=content))
    assert pages[0].section_path == ["Quick start"]


def test_headerless_table_keeps_first_fact_and_never_turns_its_value_into_a_key():
    table = TableData(bbox=[0, 0, 100, 100], rows=[["Printer type", "Inkjet"], ["Memory", "128MB"]],
                      headers=["Printer type", "Inkjet"], markdown="")
    rows = table_blocks(table, 1, 0)
    assert len(rows) == 2
    assert "Printer type" in rows[0].text and "Inkjet" in rows[0].text
    assert "Memory" in rows[1].text and "128MB" in rows[1].text
    assert "Inkjet:" not in rows[1].text


def test_header_modes_preserve_unknown_rows_and_support_known_or_explicit_headers():
    table = TableData(bbox=[0, 0, 100, 100], rows=[["Model", "Yield"], ["MFC-A100DW", "3000"]],
                      headers=["Model", "Yield"], markdown="")
    automatic = table_blocks(table, 1, 0)
    assert len(automatic) == 1 and automatic[0].applicable_models == ["MFC-A100DW"]
    assert "Yield: 3000" in automatic[0].text
    assert len(table_blocks(table, 1, 0, header_mode="none")) == 2
    unusual = table.model_copy(update={"headers": ["Unusual heading", "Another heading"]})
    assert len(table_blocks(unusual, 1, 0)) == 2
    assert len(table_blocks(unusual, 1, 0, header_mode="first_row")) == 1


def test_layout_preserves_headerless_specification_first_row(lab_env):
    path = lab_env / "data/pdfs/headerless.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for x in (40, 210, 390):
            page.draw_line((x, 70), (x, 130))
        for y in (70, 100, 130):
            page.draw_line((40, y), (390, y))
        for x, y, text in [(50, 90, "Printer type"), (220, 90, "Inkjet"),
                           (50, 120, "Memory"), (220, 120, "128MB")]:
            page.insert_text((x, y), text)
        pdf.save(path)
    _, pages = layout(path, LayoutParams())
    rows = [b for b in pages[0].blocks if b.kind == "table_row"]
    assert len(rows) == 2
    assert "Printer type" in rows[0].text and "Inkjet" in rows[0].text
    assert "Inkjet: 128MB" not in pages[0].text


@pytest.mark.parametrize("text", ["관련 모델: MFC-A100DW/MFC-B200DW",
                                  "관련 모델 : MFC-A100DW/MFC-B200DW",
                                  "## MFC-A100DW/MFC-B200DW",
                                  "**MFC-A100DW/MFC-B200DW**"])
def test_explicit_model_scope_headers(text):
    assert model_scope_header(text) == ["MFC-A100DW", "MFC-B200DW"]


@pytest.mark.parametrize("text", [">> MFC-A100DW/MFC-B200DW", "|Model|MFC-A100DW|",
                                  "MFC-A100DW에서 설정을 선택합니다.", "(MFC-A100DW) only"])
def test_navigation_table_and_inline_model_mentions_do_not_change_scope(text):
    assert model_scope_header(text) is None


def test_model_queries_with_korean_particles_do_not_lose_exact_model():
    assert find_models_in_query("MFC-T930DW에서 와이파이를 끄려면?") == ["MFC-T930DW"]
    assert find_models("MFC-T930DW에서는") == ["MFC-T930DW"]
    assert find_models_in_query("xMFC-T930DW") == []
    assert find_models_in_query("MFC-T930DWabcde") == []


def _document_page(blocks=None, text=""):
    doc = Document(document_id="scope", source_file="scope.pdf", title="Manual", page_count=2, sha256="x",
                   document_models=["MFC-A100DW", "MFC-B200DW"])
    page = DocumentPage(document_id=doc.document_id, source_file=doc.source_file, pdf_page=2, printed_page="1",
                        section_title="Operation", section_path=["Operation"], text=text, raw_text=text,
                        blocks=blocks or [])
    return doc, page


def _structured_chunks(doc, pages, extra=None):
    steps = [{"op": "structured", "params": {"size": 900}}]
    if extra:
        steps.append(extra)
    return build_levels(build_stream(doc, pages), ChunkingSpec.model_validate({"levels": [{"steps": steps}]}))


def test_structured_scope_flows_from_headers_but_never_from_table_cells():
    blocks = [
        ContentBlock(text="관련 모델 : MFC-A100DW", kind="paragraph"),
        ContentBlock(text="1. Open the A cover.", kind="procedure"),
        ContentBlock(text="MFC-B200DW", kind="table_row"),
        ContentBlock(text="2. Close the A cover.", kind="procedure"),
        ContentBlock(text="## MFC-B200DW", kind="heading"),
        ContentBlock(text="1. Open the B cover.", kind="procedure"),
    ]
    doc, page = _document_page(blocks)
    chunks = _structured_chunks(doc, [page])
    assert next(c for c in chunks if "Open the A" in c.text).applicable_models == ["MFC-A100DW"]
    assert next(c for c in chunks if "Close the A" in c.text).applicable_models == ["MFC-A100DW"]
    assert next(c for c in chunks if "Open the B" in c.text).applicable_models == ["MFC-B200DW"]


def test_wrapped_related_models_and_markdown_headers_work_in_plain_text():
    doc, page = _document_page(text="관련 모델 : MFC-A100DW/\nMFC-B200DW\nShared operation.\n"
                                   ">> MFC-A100DW\nShared navigation.\n## MFC-B200DW\nB-only operation.")
    stream = build_stream(doc, [page])
    shared = next(s for s in stream.segments if "Shared operation" in stream.text[s.start:s.end])
    specific = next(s for s in stream.segments if "B-only" in stream.text[s.start:s.end])
    assert shared.models == ["MFC-A100DW", "MFC-B200DW"]
    assert specific.models == ["MFC-B200DW"]


def test_merge_small_does_not_cross_explicit_model_or_condition_boundaries():
    blocks = [
        ContentBlock(text="First operation.", applicable_models=["MFC-A100DW"], conditions=["A4"]),
        ContentBlock(text="Second operation.", applicable_models=["MFC-B200DW"], conditions=["A4"]),
        ContentBlock(text="Third operation.", applicable_models=["MFC-B200DW"], conditions=["Letter"]),
    ]
    doc, page = _document_page(blocks)
    chunks = _structured_chunks(doc, [page], {"op": "merge_small", "params": {"min_size": 1000, "max_size": 0}})
    assert len(chunks) == 3
    assert [c.applicable_models for c in chunks] == [["MFC-A100DW"], ["MFC-B200DW"], ["MFC-B200DW"]]
    assert [c.conditions for c in chunks] == [["A4"], ["A4"], ["Letter"]]



def test_lettered_menu_substeps_stay_with_numbered_procedure():
    texts = ["1. Press Wi-Fi.", "2. Choose the option.", "a. Select WLAN Enable.", "b. Select On or Off."]
    blocks = [ContentBlock(text=t, kind=content_kind(t), applicable_models=["MFC-A100DW"]) for t in texts]
    grouped = group_procedures(blocks)
    assert len(grouped) == 1
    assert all(t in grouped[0].text for t in texts)


def test_repair_keeps_unaligned_external_content_and_reports_review(lab_env):
    from app.operators._external_repair import repair_manual_content

    original = "External explanation without a matching PDF anchor.\n## MFC-B200DW\nB-only operation."
    content = json.dumps({"pages": [
        {"source_file": "sample_manual.pdf", "pdf_page": 2, "section_path": ["Wrong previous section"],
         "text": original},
        {"source_file": "sample_manual.pdf", "pdf_page": 3, "section_path": ["Wrong previous section"],
         "text": "Improved OCR and figure description to retain."},
    ]})
    repaired, report = repair_manual_content(content, lab_env / "data/pdfs")
    data = json.loads(repaired)
    assert data["pages"][0]["text"] == original
    assert data["pages"][1]["text"] == "Improved OCR and figure description to retain."
    assert not report["source_layout_fallbacks"]
    assert report["model_scope_review"] and report["external_body_replacements"] == 0
    assert len(report["section_paths_repaired"]) == 2
    again, next_report = repair_manual_content(repaired, lab_env / "data/pdfs")
    assert json.loads(again) == data
    assert not next_report["model_headers_restored"]


@pytest.mark.parametrize("structured", [False, True])
def test_wrapped_navigation_never_establishes_model_scope(structured):
    text = ">> MFC-A100DW/\nMFC-B200DW\nGeneral information for all models."
    doc, page = _document_page(blocks=[ContentBlock(text=text)] if structured else None,
                              text="" if structured else text)
    stream = build_stream(doc, [page])
    assert all(segment.basis == "document_default" for segment in stream.segments)
    assert text in stream.text  # Scope detection must not rewrite original line breaks.


def test_internal_header_replaces_previous_annotation_and_flows_to_next_block():
    blocks = [ContentBlock(text="Existing operation.\n## MFC-B200DW\nNew B operation.",
                           applicable_models=["MFC-A100DW"]),
              ContentBlock(text="B continuation.")]
    doc, page = _document_page(blocks)
    stream = build_stream(doc, [page])
    assert stream.segments[0].models == ["MFC-A100DW"]
    assert all(segment.models == ["MFC-B200DW"] for segment in stream.segments[1:])


def test_related_model_header_alone_is_not_a_search_chunk():
    doc, page = _document_page(text="관련 모델 : MFC-A100DW")
    assert _structured_chunks(doc, [page]) == []


def test_repair_keeps_external_quick_start_without_unverified_scope_insertion(lab_env):
    from app.core.parsing.repair import repair_manual_content

    path = lab_env / "data/pdfs/quick_start.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 60), "MFC-A100DW")
        page.insert_text((40, 100), "1. Fill the tank.")
        pdf.save(path)
    content = json.dumps({"pages": [{"source_file": path.name, "pdf_page": 1,
                                    "section_path": ["Quick start"], "text": "External text without model scope."}]})
    repaired, report = repair_manual_content(content, path.parent)
    assert not report["source_layout_fallbacks"]
    page = json.loads(repaired)["pages"][0]
    assert page["section_path"] == ["Quick start"]
    assert page["text"] == "External text without model scope."


def test_figure_outline_detected_as_table_is_not_used_as_a_table():
    """F1: 그림 테두리를 7열 표로 잡으면 글자 든 칸이 1개뿐이다 → 표로 쓰지 않는다. 실제 표는 걸리지 않는다."""
    from app.operators.structured_parse_ops import _figure_like

    figure = TableData(bbox=[0, 0, 100, 100], markdown="",
                       rows=[["1\nstep three text", None, None, None, None, None, None],
                             [None, "", None, None, "", None, ""], [None, None, "", "", None, "", None]])
    sparse_but_real = TableData(bbox=[0, 0, 100, 100], markdown="",
                                rows=[["Model", "Yield", ""], ["MFC-A100DW", "", "3000"], ["", "", ""]])
    assert _figure_like(figure)
    assert not _figure_like(sparse_but_real)
    assert not _figure_like(TableData(bbox=[0, 0, 1, 1], markdown="", rows=[["only"]]))


def test_layout_keeps_lines_inside_a_table_area_that_no_cell_captured(lab_env):
    """F1: 표 영역과 겹쳐도 어느 칸에도 없는 본문 줄은 지우지 않는다."""
    import pymupdf

    from app.operators.parse_ops import ParseContext
    from app.operators.structured_parse_ops import LayoutParams, layout

    path = lab_env / "data/pdfs/figure_table.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page()
    for x in (50, 150, 250, 350):  # 선으로 3칸짜리 격자를 그리고, 격자 안에 칸과 상관없이 문장 두 줄을 둔다
        page.draw_line((x, 100), (x, 300))
    for y in (100, 200, 300):
        page.draw_line((50, y), (350, y))
    page.insert_text((60, 150), "A1", fontsize=10)
    page.insert_text((60, 250), "3. Pull the green levers.", fontsize=10)
    page.insert_text((160, 260), "4. Remove the jammed paper.", fontsize=10)
    pdf.save(path)
    _, pages = layout(path, LayoutParams(), ParseContext(pages=range(0, 1)))
    text = "".join(pages[0].text.split())
    assert "Pullthegreenlevers" in text and "Removethejammedpaper" in text
