"""External parser imports keep content and provenance without changing the parsing core."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json

import pytest
from pydantic import ValidationError

from app import operators
from app.config import Step
from app.core.parsing.pymupdf_parser import parse_pdf
from app.core.parsing.structured import render_blocks
from app.experiments import data_versions, lab_history
from app.experiments.workbench import source_results
from app.operators._parsing_provenance import audit_page, read_saved_page, text_sha256
from app.operators.parse_ops import ParseContext
from app.operators.structured_parse_ops import ManualPage, ManualParseParams, manual_parse
from app.schemas.models import ContentBlock, DocumentPage, ParsingProvenance, TableData
from app.storage import input_blobs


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


def _legacy_row(document, page):
    row = page.model_dump(mode="json")
    row.update(
        text="# MFC-A100DW\nA model-specific procedure and figure explanation.",
        blocks=[{"kind": "figure", "text": "A figure identifies the LINE socket."}],
        tables=[{"bbox": [], "rows": [], "markdown": ""}],
        restoration={"source_file": document.source_file, "pdf_page": page.pdf_page,
                     "source_sha256": document.sha256,
                     "content_markdown": "# MFC-A100DW\nA model-specific procedure and figure explanation."},
        restoration_provenance={"sidecar": "immutable/page.json", "adapter": "legacy-import"},
        review_status="needs_review", review_method="external visual review",
        unresolved=["Check model scope"], navigation_only=False,
        links=[{"target_page": 3}], images=[],
    )
    return row


def test_saved_page_warnings_preserve_both_representations_and_legacy_review(lab_env):
    _, document, pages = _source(lab_env)
    row = _legacy_row(document, pages[1])
    before = deepcopy(row)
    page = read_saved_page(document, row)
    assert row == before
    assert page.text == before["text"] and page.raw_text == before["raw_text"]
    assert page.blocks == [ContentBlock.model_validate(block) for block in before["blocks"]]
    assert page.import_metadata["legacy_fields"]["restoration"] == before["restoration"]
    assert page.import_metadata["legacy_fields"]["unresolved"] == ["Check model scope"]
    assert page.import_metadata["legacy_fields"]["review_status"] == "needs_review"
    codes = {warning.code for warning in page.fidelity_warnings}
    assert codes == {"text_blocks_mismatch", "text_models_missing_from_blocks", "empty_table"}
    assert next(w for w in page.fidelity_warnings if w.models).models == ["MFC-A100DW"]
    assert page.parsing_provenance is None  # A label/review method does not identify the producing model.
    assert audit_page(document, page) == page
    assert read_saved_page(document, page.model_dump(mode="json")) == page


def test_model_annotations_count_as_preserved_scope_and_blank_form_is_not_an_empty_table(lab_env):
    _, document, pages = _source(lab_env)
    page = pages[1].model_copy(update={
        "text": "MFC-A100DW: SSID form",
        "blocks": [ContentBlock(text="SSID form", applicable_models=["MFC-A100DW"])],
        "tables": [TableData(bbox=[], rows=[["SSID", ""], ["Network key", ""]], markdown="")],
    })
    assert {w.code for w in audit_page(document, page).fidelity_warnings} == {"text_blocks_mismatch"}


@pytest.mark.parametrize("field,value", [("source_sha256", "0" * 64), ("source_file", "wrong.pdf"), ("pdf_page", 3)])
def test_legacy_saved_source_identity_mismatch_is_rejected(lab_env, field, value):
    _, document, pages = _source(lab_env)
    row = _legacy_row(document, pages[1])
    row["restoration"][field] = value
    with pytest.raises(ValueError, match=field):
        read_saved_page(document, row)


def test_saved_version_reuse_preserves_import_lineage_without_mutating_history(lab_env):
    path, document, pages = _source(lab_env)
    rows = [page.model_dump(mode="json") for page in pages]
    rows[1] = _legacy_row(document, pages[1])
    content = _encoded({"source_file": path.name, "pdf_page": 2, "text": rows[1]["text"]})
    parse = data_versions.normalize_parse(Step(op="manual", params={"content": content})).model_dump()
    metadata = {"adapter": "legacy-import", "source_jsonl_sha256": "a" * 64, "status": "draft"}
    inputs = {"scope": "version", "settings": {"parse": parse}, "parents": [], "page_count": len(rows),
              "import_metadata": metadata}
    rid = lab_history.save("pdf", "test-owner", "Luna Refine fixture", inputs,
                          {"documents": [document.model_dump()], "rows": rows})
    ref = data_versions.VersionRef(kind="version", record_id=rid, filename=path.name)
    snapshot = source_results.load_saved("parse", [ref], "test-owner")
    saved = snapshot.payloads["parse"]
    assert saved["rows"][1]["import_metadata"]["legacy_fields"]["restoration"] == rows[1]["restoration"]
    assert saved["rows"][1]["links"] == rows[1]["links"]
    assert saved["rows"][1]["fidelity_warnings"]
    assert "restoration" not in saved["rows"][1]  # One copy remains inside the generic metadata envelope.
    assert saved["source_imports"] == [{"source": ref.model_dump(), "import_metadata": metadata}]
    assert "parsing_provenance" not in saved["rows"][1]
    assert snapshot.configs["parse"] == parse
    original = lab_history.saved_output("pdf", "test-owner", rid, version=True)
    assert original["inputs"] == inputs and original["payload"]["rows"] == rows


def test_combining_document_sources_keeps_each_import_and_page_provenance():
    def snapshot(name, record, model):
        entry = {"source_file": name, "pdf_page": 1, "text": "A page",
                 "provenance": {"declared_model": model, "declaration_source": "artifact"}}
        config = {"op": "manual", "params": {"content": _encoded(entry)}}
        source = {"source": {"kind": "version", "record_id": record, "filename": name},
                  "import_metadata": {"adapter": record}}
        return source_results.Snapshot(
            {"parse": config},
            {"parse": {"documents": [{"source_file": name}], "rows": [{"source_file": name}],
                       "source_imports": [source]}})
    a, b = snapshot("a.pdf", "version-a", "model-a"), snapshot("b.pdf", "version-b", "model-b")
    merged = source_results._merge([a, b])
    assert merged.payloads["parse"]["source_imports"] == [
        *a.payloads["parse"]["source_imports"], *b.payloads["parse"]["source_imports"]]
    entries = json.loads(input_blobs.get(merged.configs["parse"]["params"]["content_ref"]))["pages"]
    assert [entry["provenance"]["declared_model"] for entry in entries] == ["model-a", "model-b"]


@pytest.mark.parametrize("role", ["body", "cover", "toc", "navigation", "unknown"])
def test_explicit_page_role_is_preserved_without_filename_or_page_number_inference(lab_env, role):
    path, document, pages = _source(lab_env)
    raw = {"source_file": path.name, "pdf_page": 2, "text": "External body", "page_role": role}
    _, result = manual_parse(path, ManualParseParams(content=_encoded(raw), extract_tables=False))
    assert result[1].page_role == role
    assert result[0].page_role is None  # Cover position alone is not a role declaration.
    assert DocumentPage.model_validate(result[1].model_dump()).page_role == role


def test_legacy_navigation_role_is_explicit_and_can_be_overridden(lab_env):
    _, document, pages = _source(lab_env)
    row = _legacy_row(document, pages[1])
    row["navigation_only"] = True
    saved = read_saved_page(document, row)
    assert saved.page_role == "navigation"
    assert saved.import_metadata["legacy_fields"]["navigation_only"] is True
    assert read_saved_page(document, {**row, "page_role": "body"}).page_role == "body"



def test_reused_embeddings_publish_original_parsing_provenance_without_reexecution(lab_env, test_cfg, monkeypatch):
    from fastapi.testclient import TestClient
    from app.api.main import app
    from app.pipeline import offline, work_steps
    from app.storage.artifacts import read_jsonl
    from tests.conftest import save_version

    path, document, original = _source(lab_env)
    content = _encoded({
        "source_file": path.name, "pdf_page": 2, "page_role": "body",
        "blocks": [{"kind": "figure", "text": "The original diagram labels the LINE socket."}],
        "provenance": {"source_sha256": document.sha256, "source_artifact": "immutable/page-2.json",
                       "declared_model": "example-model", "declaration_source": "artifact"},
    })
    client = TestClient(app)
    parsed = save_version(client, "pdf", filename=path.name,
                          parse={"op": "manual", "params": {"content": content, "extract_images": False}})
    chunks = save_version(client, "chunking", source=parsed, chunking=test_cfg.chunking.model_dump())
    embedded = save_version(client, "embedding", source=chunks, embed={"op": "hash", "params": {"dim": 16}})

    def unexpected(*args, **kwargs):
        pytest.fail("Saved source reuse must not rerun parsing or embedding.")

    monkeypatch.setattr(work_steps, "parse_document", unexpected)
    monkeypatch.setattr(offline, "embed_index", unexpected)
    work = client.post("/api/rag-work", json={"source_files": [path.name]}).json()
    root = f"/api/rag-work/{work['work_id']}"
    result = client.post(f"{root}/steps/embed", json={"revision": work["revision"], "config": {},
                                                    "sources": [embedded]})
    assert result.is_success, result.text
    iv = client.get(f"{root}/steps/embed").json()["result"]["summary"]["index_version"]
    archived = read_jsonl(f"parsed/{path.stem}__{iv}.jsonl")
    assert len(archived) == len(original)
    page = archived[1]
    assert page["raw_text"] == original[1].raw_text
    assert page["page_role"] == "body"
    assert page["blocks"][0]["kind"] == "figure"
    assert page["parsing_provenance"]["source_artifact"] == "immutable/page-2.json"
    assert page["parsing_provenance"]["declared_model"] == "example-model"
    assert page["parsing_provenance"]["refined_text_sha256"] == text_sha256(page["text"])


def test_new_manual_input_retains_generic_review_metadata(lab_env):
    path, _, _ = _source(lab_env)
    metadata = {"review": {"status": "needs_review", "unresolved": ["Figure legend unclear"]},
                "correction_manifest": "reviewed-input-v2.json"}
    content = _encoded({"source_file": path.name, "pdf_page": 2, "text": "Reviewed source body",
                        "import_metadata": metadata})
    _, pages = manual_parse(path, ManualParseParams(content=content))
    assert pages[1].import_metadata == metadata
    assert pages[1].text == "Reviewed source body"
