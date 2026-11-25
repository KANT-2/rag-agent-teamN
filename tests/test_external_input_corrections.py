"""Reviewed corrections are data; source guards work for arbitrary documents."""
import hashlib
import json
import re

import pymupdf
import pytest

from app.operators._external_corrections import apply_verified_corrections, digest
from app.operators._external_repair import repair_manual_content
from app.schemas.models import ContentBlock


def scope_detector(text):
    return [(match.start(), [match.group(1)]) for match in re.finditer(r"^(Region (?:EU|US))\s*$", text, re.M)]


def source_pdf(path):
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 50), "Installation guide")
        page = pdf.new_page()
        for y, text in [(50, "Voltage selection"), (85, "Region EU"), (120, "1. Connect the adapter."),
                        (155, "2. Select 230 V."), (205, "Region US"), (240, "1. Connect the adapter."),
                        (275, "2. Select 120 V.")]:
            page.insert_text((40, y), text)
        pdf.save(path)


@pytest.mark.parametrize("structured", [False, True])
def test_verified_scope_insertion_keeps_refined_symbols_and_figures(lab_env, structured):
    path = lab_env / "data/pdfs/voltage_guide.pdf"
    source_pdf(path)
    external = "Figure: the arrow points upward ▲.\n\n1. Connect the adapter.\n\n2. Select 230 V.\n\nRegion US\n\n1. Connect the adapter.\n\n2. Select 120 V."
    page = {"source_file": path.name, "pdf_page": 2, "section_path": ["Installation"], "text": external}
    if structured:
        page.pop("text")
        page["blocks"] = [{"kind": "figure" if i == 0 else "paragraph", "text": text}
                          for i, text in enumerate(external.split("\n\n"))]
    content = json.dumps({"pages": [page]})
    output, report = repair_manual_content(content, path.parent, scope_detector=scope_detector)
    result = json.loads(output)["pages"][0]
    if structured:
        expected = [ContentBlock.model_validate(block).model_dump(exclude_none=True) for block in page["blocks"]]
        assert result["blocks"][0] == expected[0]
        assert [block for block in result["blocks"] if block["kind"] != "heading"] == expected
        body = "\n\n".join(block["text"] for block in result["blocks"])
    else:
        body = result["text"]
        assert body.replace("Region EU\n\n", "", 1) == external
    assert "▲" in body
    assert body.index("Region EU") < body.index("2. Select 230 V.") < body.index("Region US")
    assert len(report["model_headers_restored"]) == 1 and report["external_body_replacements"] == 0
    again, second = repair_manual_content(output, path.parent, scope_detector=scope_detector)
    assert json.loads(again) == json.loads(output)
    assert not second["model_headers_restored"]


def correction_fixture(tmp_path):
    filename = "benefits.pdf"
    raw = b"immutable source fixture"
    (tmp_path / filename).write_bytes(raw)
    text = "Annual leave is 18 days. Wrong continuation."
    content = json.dumps({"pages": [{"source_file": filename, "pdf_page": 1, "text": text}]})
    manifest = {"schema": "verified_pdf_data_corrections_v1", "source_file": filename,
                "source_sha256": hashlib.sha256(raw).hexdigest(), "corrections": [
                    {"id": "remove-unverified-continuation", "type": "replace_exact_span", "pdf_page": 1,
                     "text_sha256": digest(text), "exact_old_span": " Wrong continuation.", "replacement": ""}]}
    return content, manifest


def test_correction_uses_exact_input_and_pdf_hash_without_mutating_source(tmp_path):
    content, manifest = correction_fixture(tmp_path)
    output, report = apply_verified_corrections(content, manifest, tmp_path)
    assert json.loads(output)["pages"][0]["text"] == "Annual leave is 18 days."
    assert "Wrong continuation" in content
    assert report["historical_source_modified"] is False
    assert (tmp_path / "benefits.pdf").read_bytes() == b"immutable source fixture"


@pytest.mark.parametrize("failure", ["pdf_hash", "text_hash", "nonunique", "structured"])
def test_correction_refuses_unverifiable_or_stale_inputs(tmp_path, failure):
    content, manifest = correction_fixture(tmp_path)
    if failure == "pdf_hash":
        manifest["source_sha256"] = "0" * 64
    elif failure == "text_hash":
        manifest["corrections"][0]["text_sha256"] = "0" * 64
    elif failure == "nonunique":
        manifest["corrections"][0]["exact_old_span"] = "does not exist"
    else:
        pages = json.loads(content)["pages"]
        pages[0]["blocks"] = [{"text": pages[0]["text"]}]
        content = json.dumps({"pages": pages})
    with pytest.raises(ValueError):
        apply_verified_corrections(content, manifest, tmp_path)


def test_three_scopes_sharing_one_external_anchor_are_all_withheld():
    from app.operators._external_repair import _insert_headers
    from app.operators.structured_parse_ops import ManualPage
    def detector(text):
        return [(match.start(), [match.group(1)]) for match in re.finditer(r"^(Scope [ABC])$", text, re.M)]
    blocks = [ContentBlock(text=text) for name in "ABC"
              for text in ("Scope " + name, "1. Connect the power adapter.")]
    page = ManualPage(source_file="any.pdf", pdf_page=1, text="1. Connect the power adapter.")
    output, edits, warnings = _insert_headers(page, blocks, {("Scope A",), ("Scope B",), ("Scope C",)}, detector)
    assert output.text == page.text and not edits
    assert sum(item["reason"] == "conflicting_model_headers_at_same_anchor" for item in warnings) == 3


def test_unresolved_following_scope_never_inherits_a_partially_restored_header():
    from app.operators._external_repair import _insert_headers
    from app.operators.structured_parse_ops import ManualPage
    def detector(text):
        return [(match.start(), [match.group(1)]) for match in re.finditer(r"^(Scope [AB])$", text, re.M)]
    blocks = [ContentBlock(text=value) for value in
              ("Scope A", "1. Connect the power adapter.", "Scope B", "2. Turn the blue valve.")]
    text = "1. Connect the power adapter.\n\nFigure: turn the valve shown in blue."
    page = ManualPage(source_file="any.pdf", pdf_page=1, text=text)
    output, edits, warnings = _insert_headers(page, blocks, {("Scope A",), ("Scope B",)}, detector)
    assert output.text == text and not edits
    assert any(item["reason"] == "scope_boundary_set_incomplete" for item in warnings)


def test_pattern_header_restoration_preserves_the_detector_syntax():
    from app.operators._external_repair import _insert_headers
    from app.operators.structured_parse_ops import ManualPage
    def detector(text):
        return [(match.start(), [match.group(1)]) for match in re.finditer(r"^## (Plan Basic)$", text, re.M)]
    blocks = [ContentBlock(text="## Plan Basic"), ContentBlock(text="The limit is five active users.")]
    page = ManualPage(source_file="any.pdf", pdf_page=1, text="The limit is five active users.")
    output, edits, warnings = _insert_headers(page, blocks, {("Plan Basic",)}, detector)
    assert output.text.startswith("## Plan Basic\n\n")
    assert detector(output.text) == [(0, ["Plan Basic"])]
    assert len(edits) == 1 and not warnings


@pytest.mark.parametrize("native,refined", [("Dose: 1.0 mg daily.", "Dose: 10 mg daily."),
                                            ("Temperature is -5 C.", "Temperature is 5 C.")])
def test_numeric_semantics_are_never_removed_for_header_alignment(native, refined):
    from app.operators._external_repair import _insert_headers
    from app.operators.structured_parse_ops import ManualPage
    def detector(text):
        return [(0, ["Group A"])] if text.strip() == "Group A" else []
    blocks = [ContentBlock(text="Group A"), ContentBlock(text=native)]
    page = ManualPage(source_file="any.pdf", pdf_page=1, text=refined)
    output, edits, warnings = _insert_headers(page, blocks, {("Group A",)}, detector)
    assert output.text == refined and not edits and warnings


def test_source_header_and_first_body_in_same_block_restore_the_first_boundary():
    from app.operators._external_repair import _insert_headers
    from app.operators.structured_parse_ops import ManualPage
    def detector(text):
        return [(match.start(), [match.group(1)]) for match in re.finditer(r"^(Scope [AB])$", text, re.M)]
    blocks = [ContentBlock(text=text) for text in
              ("Scope B", "Previous group content.", "Scope A\nFirst new group content.", "Second new group content.")]
    external = "Scope B\nPrevious group content.\nFirst new group content.\nSecond new group content."
    page = ManualPage(source_file="any.pdf", pdf_page=1, text=external)
    output, edits, warnings = _insert_headers(page, blocks, {("Scope A",)}, detector)
    assert "Scope A\n\nFirst new group content." in output.text
    assert output.text.replace("Scope A\n\n", "", 1) == external
    assert len(edits) == 1 and not warnings
