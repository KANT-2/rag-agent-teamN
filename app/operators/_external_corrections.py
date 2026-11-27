"""Apply reviewed input-data corrections with hashes and exact, unique anchors.

This module has no document-specific cases. A correction manifest is evidence-bearing
data, never executable code. Historical inputs are not modified.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from app.core.files import sha256_file
from app.operators.structured_parse_ops import ManualPages


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def apply_verified_corrections(content: str, manifest: dict[str, Any], pdf_dir: Path) -> tuple[str, dict]:
    if manifest.get("schema") != "verified_pdf_data_corrections_v1":
        raise ValueError("Unsupported correction manifest schema")
    filename = manifest["source_file"]
    if Path(filename).name != filename:
        raise ValueError("source_file must be a PDF filename")
    pdf_hash = sha256_file(pdf_dir / filename)
    if pdf_hash != manifest["source_sha256"]:
        raise ValueError("Correction source PDF SHA256 does not match")
    supplied = ManualPages.model_validate_json(content)
    originals = {page.pdf_page: page for page in supplied.pages if page.source_file == filename}
    copies = {number: page.model_copy(deep=True) for number, page in originals.items()}

    def check_original(number, expected):
        page = originals[number]
        if page.blocks or page.text is None:
            raise ValueError("Text correction requires a text-only page; regenerate structured blocks explicitly")
        if digest(page.text) != expected:
            raise ValueError(f"Original text SHA256 mismatch at PDF page {number}")

    # Validate every precondition against the unmodified input, before applying any edit.
    for change in manifest.get("corrections", []):
        if change["type"] == "move_verified_span":
            check_original(change["source_pdf_page"], change["source_text_sha256"])
            check_original(change["target_pdf_page"], change["target_text_sha256"])
        elif change["type"] == "replace_exact_span":
            check_original(change["pdf_page"], change["text_sha256"])
        else:
            raise ValueError("Unsupported correction type")
    for change in manifest.get("section_path_updates", []):
        check_original(change["pdf_page"], change["text_sha256"])
        if originals[change["pdf_page"]].section_path != change["exact_old_value"]:
            raise ValueError("Original section path does not match")

    def replace(number, old, new):
        text = copies[number].text
        if not old or text.count(old) != 1:
            raise ValueError(f"Correction requires one exact match at PDF page {number}")
        copies[number] = copies[number].model_copy(update={"text": text.replace(old, new, 1)})

    for change in manifest.get("corrections", []):
        if change["type"] == "move_verified_span":
            replace(change["source_pdf_page"], change["exact_old_span"], change["replacement"])
            anchor = change["target_exact_insertion_anchor"]
            replace(change["target_pdf_page"], anchor, change["insert_before_anchor"] + anchor)
        else:
            replace(change["pdf_page"], change["exact_old_span"], change["replacement"])
    for change in manifest.get("section_path_updates", []):
        number = change["pdf_page"]
        copies[number] = copies[number].model_copy(update={"section_path": change["replacement_value"]})
    output = ManualPages(pages=[copies[page.pdf_page] if page.source_file == filename else page
                               for page in supplied.pages]).model_dump_json(exclude_none=True)
    changed = [{"pdf_page": number, "before_text_sha256": digest(originals[number].text),
                "after_text_sha256": digest(page.text)}
               for number, page in copies.items() if page != originals[number]]
    return output, {"source_file": filename, "source_sha256": pdf_hash,
                    "source_content_sha256": digest(content), "result_content_sha256": digest(output),
                    "correction_ids": [change["id"] for change in manifest.get("corrections", [])],
                    "section_path_updates": len(manifest.get("section_path_updates", [])),
                    "changed_pages": changed, "historical_source_modified": False}
