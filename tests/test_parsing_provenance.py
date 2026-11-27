"""External parser imports keep content and provenance without changing the parsing core."""
from __future__ import annotations

import hashlib
import json

import pytest
from pydantic import ValidationError

from app import operators
from app.core.parsing.pymupdf_parser import parse_pdf
from app.core.parsing.structured import render_blocks
from app.operators._parsing_provenance import audit_page, text_sha256
from app.operators.parse_ops import ParseContext
from app.operators.structured_parse_ops import ManualPage, ManualParseParams, manual_parse
from app.schemas.models import ContentBlock, DocumentPage, ParsingProvenance, TableData


def _encoded(page):
    return json.dumps({"pages": [page]}, ensure_ascii=False)


def _source(lab_env):
    path = lab_env / "data/pdfs/sample_manual.pdf"
    document, pages = parse_pdf(path, extract_tables=False)
    return path, document, pages


def test_legacy_defaults_and_manual_parameter_serialization_stay_unchanged(lab_env):
    _, _, pages = _source(lab_env)
    assert set(pages[1].model_dump()) == {
        "document_id", "source_file", "pdf_page", "printed_page", "breadcrumb", "section_title",
        "section_path", "text", "raw_text", "tables", "models_mentioned", "parse_ms", "errors", "blocks",
    }
    raw = {"source_file": "sample_manual.pdf", "pdf_page": 2, "text": "Original import"}
    assert ManualPage.model_validate(raw).model_dump() == {
        **raw, "section_path": None, "blocks": [],
    }
    content = _encoded(raw)
    params = operators.normalize_params("parse", "manual", {"content": content})
    # 원문은 설정에 남기지 않고 내용 해시 참조로 저장한다 (app/storage/input_blobs.py).
    assert params == {
        "extract_tables": False, "strip_breadcrumb": True, "extract_links": True, "extract_images": True,
        "section_path_policy": "source", "base_parser": "pymupdf", "missing_pages": "keep", "unmatched_files": "error",
        "content_ref": {"sha256": hashlib.sha256(content.encode()).hexdigest(), "chars": len(content)},
    }
    assert operators.normalize_params("parse", "manual", params) == params
    assert ParsingProvenance().model_dump() == {}


def test_new_manual_input_keeps_existing_text_blocks_consistency_gate():
    with pytest.raises(ValidationError, match="blocks"):
        ManualPage(source_file="manual.pdf", pdf_page=1, text="Different body",
                   blocks=[ContentBlock(text="A verified visual description.", kind="figure")])


def test_manual_provenance_binds_source_and_preserves_visual_content_without_copying_body(lab_env):
    path, document, original = _source(lab_env)
    blocks = [
        {"kind": "figure", "text": "The diagram labels the socket LINE.", "applicable_models": ["MFC-A100DW"]},
        {"kind": "table_row", "text": "Mode: duplex\nCapacity: 50", "conditions": ["A4"]},
    ]
    provenance = {
        "source_sha256": document.sha256, "source_artifact": "immutable/refine-page-2.json",
        "source_artifact_sha256": "a" * 64, "declared_model": "gpt-6-luna", "declaration_source": "user",
    }
    content = _encoded({"source_file": path.name, "pdf_page": 2, "blocks": blocks, "provenance": provenance})
    _, pages = manual_parse(path, ManualParseParams(content=content, extract_tables=False))
    page = pages[1]
    assert page.raw_text == original[1].raw_text
    assert page.blocks == [ContentBlock.model_validate(block) for block in blocks]
    assert page.text == render_blocks(page.blocks)
    saved = page.parsing_provenance.model_dump()
    assert saved.items() >= provenance.items()
    assert saved["native_text_sha256"] == text_sha256(page.raw_text)
    assert saved["refined_text_sha256"] == text_sha256(page.text)
    assert len(saved["blocks_sha256"]) == 64
    assert "prompt_sha256" not in saved
    assert not {"text", "blocks", "raw_text"} & saved.keys()
    assert not page.fidelity_warnings
    assert DocumentPage.model_validate_json(page.model_dump_json()) == page


def test_unknown_model_is_not_invented_from_import_or_artifact_name(lab_env):
    path, document, _ = _source(lab_env)
    content = _encoded({"source_file": path.name, "pdf_page": 2, "text": "External restored prose.",
                        "provenance": {"source_sha256": document.sha256, "source_artifact": "Luna-Refine.json"}})
    _, pages = manual_parse(path, ManualParseParams(content=content, extract_tables=False))
    saved = pages[1].parsing_provenance.model_dump()
    assert "declared_model" not in saved and "declaration_source" not in saved
    assert "prompt_sha256" not in saved


def test_declared_source_hash_is_checked_even_outside_preview_range(lab_env):
    path, _, _ = _source(lab_env)
    content = _encoded({"source_file": path.name, "pdf_page": 2, "text": "Imported prose",
                        "provenance": {"source_sha256": "0" * 64}})
    with pytest.raises(ValueError, match="source_sha256"):
        manual_parse(path, ManualParseParams(content=content, extract_tables=False),
                     ParseContext(pages=range(0, 1)))


def _restored_page(document, page, **restoration):
    restoration = {"source_file": document.source_file, "pdf_page": page.pdf_page,
                   "source_sha256": document.sha256, **restoration}
    return page.model_copy(update={"import_metadata": {"legacy_fields": {"restoration": restoration}}})


def test_restoration_metadata_is_reviewed_without_rewriting_the_page(lab_env):
    _, document, pages = _source(lab_env)
    page = _restored_page(document, pages[1], content_markdown="Restored text")
    audited = audit_page(document, page)
    assert audited.text == page.text
    assert "restoration_text_mismatch" in {warning.code for warning in audited.fidelity_warnings}
    assert audit_page(document, audited) == audited


def test_model_annotations_count_as_preserved_scope_and_blank_form_is_not_an_empty_table(lab_env):
    _, document, pages = _source(lab_env)
    page = pages[1].model_copy(update={
        "text": "MFC-A100DW: SSID form",
        "blocks": [ContentBlock(text="SSID form", applicable_models=["MFC-A100DW"])],
        "tables": [TableData(bbox=[], rows=[["SSID", ""], ["Network key", ""]], markdown="")],
    })
    assert {w.code for w in audit_page(document, page).fidelity_warnings} == {"text_blocks_mismatch"}


@pytest.mark.parametrize("field,value", [("source_sha256", "0" * 64), ("source_file", "wrong.pdf"), ("pdf_page", 3)])
def test_restoration_source_identity_mismatch_is_rejected(lab_env, field, value):
    _, document, pages = _source(lab_env)
    with pytest.raises(ValueError, match=field):
        audit_page(document, _restored_page(document, pages[1], **{field: value}))


@pytest.mark.parametrize("role", ["body", "cover", "toc", "navigation", "unknown"])
def test_explicit_page_role_is_preserved_without_filename_or_page_number_inference(lab_env, role):
    path, document, pages = _source(lab_env)
    raw = {"source_file": path.name, "pdf_page": 2, "text": "External body", "page_role": role}
    _, result = manual_parse(path, ManualParseParams(content=_encoded(raw), extract_tables=False))
    assert result[1].page_role == role
    assert result[0].page_role is None  # Cover position alone is not a role declaration.
    assert DocumentPage.model_validate(result[1].model_dump()).page_role == role


def test_new_manual_input_retains_generic_review_metadata(lab_env):
    path, _, _ = _source(lab_env)
    metadata = {"review": {"status": "needs_review", "unresolved": ["Figure legend unclear"]},
                "correction_manifest": "reviewed-input-v2.json"}
    content = _encoded({"source_file": path.name, "pdf_page": 2, "text": "Reviewed source body",
                        "import_metadata": metadata})
    _, pages = manual_parse(path, ManualParseParams(content=content))
    assert pages[1].import_metadata == metadata
    assert pages[1].text == "Reviewed source body"
