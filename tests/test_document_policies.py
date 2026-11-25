"""Policy boundaries and preservation across unrelated document types."""
import json

import pymupdf
import pytest
from pydantic import BaseModel

from app import operators
from app.config import ChunkingSpec, PipelineConfig
from app.core.chunking.stream import build_stream
from app.operators.document_stream_ops import DocumentStreamParams, document_v1
from app.pipeline.document_stream import document_stream
from app.schemas.models import ContentBlock, Document, DocumentPage


def records(title, text, *, role=None, page=1, section=None, blocks=None):
    doc = Document(document_id="any", source_file="any.pdf", title=title, page_count=3,
                   sha256="fixture", document_models=["MFC-A100DW"])
    item = DocumentPage(document_id="any", source_file="any.pdf", pdf_page=page, printed_page=str(page),
                        text=text, raw_text=text, section_path=section or [], page_role=role, blocks=blocks or [])
    return doc, item


@pytest.mark.parametrize("title,text", [
    ("Invoice", "Invoice INV-2048\nTotal: EUR 950.00\nPayment is due in 30 days."),
    ("Research report", "Results\nAt 22 C, the measured concentration was 4.7 mg/L."),
    ("Staff policy", "Leave policy\nFull-time employees receive 18 days of annual leave."),
    ("Router guide", "1. Connect the AC adapter.\n2. Press Power for 3 seconds."),
])
def test_generic_policy_keeps_first_page_without_toc_or_product_assumptions(title, text):
    doc, page = records(title, text)
    stream = document_v1(doc, [page], DocumentStreamParams())
    assert text in stream.text and stream.page_starts == {1: 0}
    assert all(not segment.models for segment in stream.segments)
    assert stream.document.document_models == []


def test_only_declared_roles_are_excluded_and_unknown_first_pages_survive():
    doc, cover = records("Guide", "A document title", role="cover")
    _, first = records("Guide", "Unnumbered useful introduction", page=2)
    _, navigation = records("Guide", "Internal navigation", role="navigation", page=3)
    stream = document_v1(doc, [cover, first, navigation], DocumentStreamParams())
    assert stream.text == first.text + "\n"
    assert set(stream.page_starts) == {2}
    kept = document_v1(doc, [cover, first], DocumentStreamParams(exclude_roles=[]))
    assert cover.text in kept.text


def test_generic_scope_uses_explicit_annotations_for_any_entity():
    blocks = [ContentBlock(text="Voltage is 230 V.", applicable_models=["Region EU"]),
              ContentBlock(text="Voltage is 120 V.", applicable_models=["Region US"])]
    doc, page = records("Electrical specification", "", blocks=blocks)
    stream = document_v1(doc, [page], DocumentStreamParams())
    assert [part.models for part in stream.segments] == [["Region EU"], ["Region US"]]


def test_domain_scope_is_opt_in_and_custom_pattern_requires_no_core_change():
    doc, page = records("Service tiers", "## Plan Basic\nLimit is 5 users.\n## Plan Pro\nLimit is 25 users.")
    stream = document_v1(doc, [page], DocumentStreamParams(
        scope_policy="pattern", scope_pattern=r"^## (?P<scope>Plan [A-Za-z]+)$"))
    assert [segment.models for segment in stream.segments] == [["Plan Basic"], ["Plan Pro"]]
    literal = document_v1(doc, [page], DocumentStreamParams())
    assert all(not segment.models for segment in literal.segments)


def test_new_stream_operator_is_registered_and_selected_without_engine_changes():
    class Params(BaseModel):
        suffix: str = ""
    def custom(document, pages, params):
        copied = [page.model_copy(update={"text": page.text + params.suffix}) for page in pages]
        return build_stream(document, copied, False, scope_markers=lambda _: [], page_selector=lambda _: True)
    op = operators.Operator("stream", "test_document_policy", "Test policy", Params, custom)
    doc, page = records("Any", "Evidence")
    with operators.registered(op):
        spec = ChunkingSpec.model_validate({"stream": {"op": op.name, "params": {"suffix": " preserved"}},
                                            "levels": [{"steps": [{"op": "split_pages"}]}]})
        assert document_stream(doc, [page], spec).text == "Evidence preserved\n"


def test_legacy_stream_configuration_and_behavior_are_unchanged(test_cfg):
    dumped = test_cfg.model_dump()
    assert "stream" not in dumped["chunking"]
    assert PipelineConfig.model_validate(dumped).config_hash() == test_cfg.config_hash()
    doc, page = records("Legacy", "First page", section=["Introduction"])
    assert document_stream(doc, [page], test_cfg.chunking).text == build_stream(
        doc, [page], test_cfg.chunking.skip_front_matter).text


def test_generic_policy_flows_through_actual_pdf_parse_and_index(lab_env, test_cfg):
    from app.pipeline.offline import build_index
    from app.pipeline.index_store import load_index

    path = lab_env / "data/pdfs/accounting_report.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "Invoice INV-2048")
        page.insert_text((40, 85), "Total: EUR 950.00")
        page.insert_text((40, 120), "Payment deadline: 30 days.")
        pdf.save(path)
    data = test_cfg.model_dump()
    data["chunking"] = {"stream": {"op": "document_v1"},
                        "levels": [{"name": "chunk", "steps": [{"op": "split_pages"}]}]}
    data["query"] = [{"op": "normalize"}]
    config = PipelineConfig.model_validate(data)
    built = build_index(config, pdfs=[path])
    index = load_index(built.index_version)
    assert any("950.00" in chunk.text and chunk.pdf_pages == [1] for chunk in index.units)
    assert all(not chunk.applicable_models for chunk in index.units)


def test_general_layout_does_not_turn_incidental_product_codes_into_scope(lab_env):
    from app.operators.structured_parse_ops import LayoutParams, layout
    path = lab_env / "data/pdfs/annual_accounts.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 40), "MFC-A100DW")
        page.insert_text((40, 80), "Annual accounting revenue: EUR 950.00")
        pdf.save(path)
    document, pages = layout(path, LayoutParams(scope_policy="none", extract_images=False))
    stream = document_v1(document, pages, DocumentStreamParams())
    assert "950.00" in stream.text
    assert not document.document_models
    assert all(block.applicable_models is None for page in pages for block in page.blocks)
    assert all(not segment.models for segment in stream.segments)
    assert "scope_policy" not in LayoutParams().model_dump()


def test_general_profile_preserves_home_prefixed_body(lab_env):
    from app.config import ROOT

    config = PipelineConfig.from_yaml(ROOT / "configs/general-documents.yaml")
    path = lab_env / "data/pdfs/housing_report.pdf"
    facts = ["Home ownership rates increased to 67.5 percent.",
             "The surveyed cohort contained 240 households."]
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for y, fact in zip((50, 90), facts):
            page.insert_text((40, y), fact)
        pdf.save(path)

    parser = operators.get("parse", config.parse.op)
    document, pages = parser.fn(path, parser.parse(config.parse.params))
    stream = document_stream(document, pages, config.chunking)
    assert all(fact in pages[0].text for fact in facts)
    assert all(fact in stream.text for fact in facts)
