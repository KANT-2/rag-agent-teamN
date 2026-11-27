from pathlib import Path

import pymupdf
import pytest

from app import operators
from app.config import ChunkingSpec
from app.core.chunking.stream import build_stream
from app.core.generation.context import assemble_context
from app.core.generation.prompts import format_context
from app.operators.chunk_ops import ChunkContext, Span
from app.operators.excerpt_context_ops import format_compact_evidence
from app.operators.parse_ops import ParseContext
from app.operators.structured_chunk_ops import OverlapParams, overlap_next
from app.operators.structured_parse_ops import LayoutParams, layout
from app.pipeline.chunk_levels import build_levels
from app.pipeline.online import to_result
from app.schemas.models import ContentBlock, Document, DocumentPage, TableReference


def stream(blocks=(), text=""):
    doc = Document(document_id="manual", source_file="manual.pdf", title="Manual", page_count=1, sha256="test")
    page = DocumentPage(document_id=doc.document_id, source_file=doc.source_file, pdf_page=1, printed_page="i",
                        text=text, raw_text=text, blocks=blocks, section_path=["Parts"])
    return build_stream(doc, [page], skip_front_matter=False)


def levels(source, *steps):
    return build_levels(source, ChunkingSpec(levels=[{"name": "chunk", "steps": steps}]))


PRESERVE = {"op": "preserve_tables"}
FIXED = {"op": "fixed", "params": {"size": 14, "overlap": 4}}


@pytest.mark.parametrize("steps", [(PRESERVE, FIXED), (FIXED, PRESERVE)])
def test_table_operator_composes_without_losing_rows_or_prose_overlap(steps):
    source = stream([ContentBlock(text="Printing instructions before the table. " * 3),
                     ContentBlock(kind="table_row", group_id="paper", text="Format: A4"),
                     ContentBlock(kind="table_row", group_id="paper", text="Capacity: 150 sheets"),
                     ContentBlock(kind="table_row", group_id="ink", text="1"),
                     ContentBlock(text="Printing instructions after the table. " * 3)])
    chunks = levels(source, *steps)
    tables = [c for c in chunks if c.table]
    assert [(c.table.group_id, c.text) for c in tables] == [("paper", "Format: A4\n\nCapacity: 150 sheets"), ("ink", "1")]
    assert all(source.text[c.char_start:c.char_end].strip() == c.text for c in chunks)
    assert all(not (max(t.char_start, c.char_start) < min(t.char_end, c.char_end))
               for t in tables for c in chunks if not c.table)
    assert any(a.char_end > b.char_start for a, b in zip(chunks, chunks[1:]) if not a.table and not b.table)


def test_large_markdown_table_repeats_header_in_budget_and_prompt_without_changing_offsets():
    header = "Model | Size"
    rows = ["| A | 125 |", "| B | large value " + "x" * 60 + " |", "| C | 300 |"]
    source = stream(text="Before the table.\n| Model | Size |\n| --- | :---: |\n" + "\n".join(rows) +
                         "\nAfter the table.\n```\n| A | B |\n| --- | --- |\n| 1 | 2 |\n```")
    chunks = [c for c in levels(source, {"op": "preserve_tables", "params": {"max_size": 50}}) if c.table]
    assert {c.table.header for c in chunks} == {header}
    assert all(sum(raw in c.text for c in chunks) == 1 for raw in rows)
    assert all(source.text[c.char_start:c.char_end].strip() == c.text and header in c.passage for c in chunks)
    oversized = next(c for c in chunks if "large value" in c.text)
    assert oversized.text == rows[1]
    hit = to_result(oversized, 1, 1, "bm25")
    kept, _ = assemble_context([hit], {}, top_k=1, max_tokens=oversized.token_count)
    assert header in format_context(kept)[0] and kept[0].text == rows[1]
    assert header in format_compact_evidence(kept)[0]
    assert not assemble_context([hit], {}, top_k=1, max_tokens=oversized.token_count - 1)[0]
    assert operators.get("represent", "text").fn([oversized], operators.get("represent", "text").parse({}), None)[0].endswith(oversized.passage)


def test_model_parent_and_condition_boundaries():
    group = {"kind": "table_row", "group_id": "t"}
    blocks = [ContentBlock(**group, text="Model A fact", applicable_models=["A"]),
              ContentBlock(**group, text="Model B fact", applicable_models=["B"]),
              ContentBlock(**group, text="Special condition value", applicable_models=["B"], conditions=["special"])]
    source = stream(blocks)
    assert [c.applicable_models for c in levels(source, PRESERVE)] == [["A"], ["B"], ["B"]]
    spec = ChunkingSpec(levels=[{"name": "parent", "steps": [PRESERVE]},
                                {"name": "child", "within": "parent", "steps": [FIXED]}])
    chunks = build_levels(source, spec)
    assert [c.text for c in chunks if c.level == "parent"] == [c.text for c in chunks if c.level == "child"]
    spec = ChunkingSpec(levels=[{"name": "parent", "steps": [FIXED]},
                                {"name": "child", "within": "parent", "steps": [PRESERVE]}])
    with pytest.raises(ValueError, match="표 행이 부모"):
        build_levels(source, spec)


def test_verified_pdf_detects_borderless_header_and_rows_and_preserves_surrounding_prose(tmp_path):
    path = tmp_path / "table.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y, row in zip((70, 90, 110), [("Model", "Size"), ("Alpha", "120 mm"), ("Beta", "240 mm")]):
            for x, val in zip((60, 240), row):
                page.insert_text((x, y), val)
        page.insert_text((60, 190), "Follow the instructions for your model.")
        pdf.save(path)
    d, pages = layout(path, LayoutParams(table_detection="verified", group_steps=False))
    tables = pages[0].tables
    assert [(t.detection, t.rows) for t in tables] == [("aligned_text", [["Model", "Size"], ["Alpha", "120 mm"], ["Beta", "240 mm"]])]
    chunks = levels(build_stream(d, pages, skip_front_matter=False), PRESERVE, FIXED)
    hit, = [c for c in chunks if c.table]
    assert "120 mm" in hit.text and "240 mm" in hit.text and "Follow" not in hit.text
    assert "Follow the instructions" in pages[0].text
    assert [o["label"] for o in operators.catalog() if o["slot"] == "chunk" and o["name"] == "preserve_tables"] == ["표 보존"]


def test_verified_pdf_retains_an_unsplit_merged_key_and_a_real_numeric_table(tmp_path):
    path = tmp_path / "merged.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for x in (50, 160, 270):
            page.draw_line((x, 50), (x, 150))
        for y in (50, 150):
            page.draw_line((50, y), (270, y))
        page.draw_line((160, 100), (270, 100))
        for x, y, val in [(60, 80, "123"), (175, 80, "45"), (175, 127, "67")]:
            page.insert_text((x, y), val)
        pdf.save(path)
    _, pages = layout(path, LayoutParams(table_detection="verified"))
    table, = pages[0].tables
    assert table.rows == [["123", "45"], ["123", "67"]]
    assert [b.text for b in pages[0].blocks if b.kind == "table_row"] == ["열 1: 123\n열 2: 45", "열 1: 123\n열 2: 67"]


def test_forward_overlap_keeps_table_and_next_instruction_while_children_remain_unique():
    source = stream([ContentBlock(kind="table_row", group_id="t", text="용지: A4"),
                     ContentBlock(kind="table_row", group_id="t", text="매수: 120장"),
                     ContentBlock(kind="procedure", text="2. 용지함을 닫습니다."),
                     ContentBlock(kind="warning", text="손을 넣지 마세요.", conditions=["전원이 켜짐"])])
    steps = [PRESERVE, {"op": "structured", "params": {"size": 12}}]
    before = levels(source, *steps)
    spec = ChunkingSpec(levels=[
        {"name": "window", "steps": [*steps, {"op": "overlap_next", "params": {"chars": 30}}]},
        {"name": "chunk", "within": "window", "steps": [PRESERVE, {"op": "split_pages"}]},
    ])
    units = build_levels(source, spec)
    windows = [u for u in units if u.level == "window"]
    chunks = [u for u in units if u.level == "chunk"]
    assert [(c.char_start, c.char_end, c.text, c.table) for c in chunks] == [
        (c.char_start, c.char_end, c.text, c.table) for c in before]
    assert windows[0].table == chunks[0].table
    assert windows[0].text.endswith(chunks[1].text)
    assert windows[0].char_end == chunks[1].char_end
    assert windows[1].char_end == chunks[1].char_end
    assert [w.child_ids for w in windows] == [[c.chunk_id] for c in chunks]
    assert levels(source, *steps, {"op": "overlap_next", "params": {"chars": 6}})[0].text == before[0].text


def test_overlap_accepts_complete_sentences_only_within_the_same_source_scope():
    source = stream([ContentBlock(text="먼저 인쇄합니다."),
                     ContentBlock(text="덮개를 엽니다. 두 번째 문장은 제한보다 깁니다."),
                     ContentBlock(kind="procedure", text="1. 버튼을 누른 후 전원이 켜질 때까지 기다립니다."),
                     ContentBlock(text="다른 모델의 설명입니다.", applicable_models=["Model X"])])
    spans = [Span(s.start, s.end, "parent") for s in source.segments]

    def apply(values, cap):
        return overlap_next(values, OverlapParams(chars=cap), ChunkContext(source))

    wide = apply(spans, 12)
    assert source.text[spans[0].end:wide[0].end] == "덮개를 엽니다."
    assert wide[1:] == spans[1:]
    assert apply(spans, 0) == spans
    # Earlier chunkers may already have cut an atomic instruction.
    part = Span(spans[2].start, spans[2].start + 6, "parent")
    assert apply([spans[1], part], 60) == [spans[1], part]
    assert apply([spans[2], spans[3]], 100) == spans[2:]
    other = Span(spans[1].start, spans[1].end, "other")
    assert apply([spans[0], other], 100) == [spans[0], other]

    labels = stream([ContentBlock(text="용지 지지대를 닫습니다."), ContentBlock(text="1\n2"),
                     ContentBlock(text="다음 단계로 진행합니다.")])
    spans = [Span(s.start, s.end) for s in labels.segments]
    assert overlap_next(spans, OverlapParams(chars=100), ChunkContext(labels)) == spans


def test_overlap_into_a_table_requires_the_header_and_a_complete_row_on_the_same_page():
    src = stream([ContentBlock(text="용지 규격을 확인합니다."),
                  ContentBlock(kind="table_row", text="종류 | 매수", group_id="paper"),
                  ContentBlock(kind="table_row", text="A4 | 150장", group_id="paper")])
    prose, header, row = src.segments
    table = TableReference(group_id="paper", header="종류 | 매수")
    spans = [Span(prose.start, prose.end), Span(header.start, row.end, table=table)]
    assert overlap_next(spans, OverlapParams(chars=header.end - header.start + 1), ChunkContext(src)) == spans
    assert overlap_next(spans, OverlapParams(chars=100), ChunkContext(src))[0].end == row.end
    header.pdf_page = row.pdf_page = 2
    assert overlap_next(spans, OverlapParams(chars=100), ChunkContext(src)) == spans


@pytest.mark.integration
def test_illustrated_tables_and_diagram_labels_in_original_manuals():
    pdfs = Path(__file__).resolve().parents[1] / "data" / "pdfs"
    params = LayoutParams(table_detection="verified", group_steps=False)
    _, ink = layout(pdfs / "inkjet_dcpt830dw.pdf", params, ParseContext(pages=[149]))
    assert [(t.detection, len(t.rows), len(t.visual_cells)) for t in ink[0].tables] == [
        ("paired_rules", 7, 6), ("paired_rules", 4, 2)]
    assert sum("[그림 · PDF 150쪽]" in b.text for b in ink[0].blocks) == 8
    _, laser = layout(pdfs / "laser_dcpl2508dw.pdf", params, ParseContext(pages=[134]))
    assert not laser[0].tables and len(laser[0].fidelity_warnings) == 4
