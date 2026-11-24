"""Reconcile saved manual input against its PDFs without mutating saved artifacts.

The caller keeps the original configuration and writes the returned content/report to a
new version. Missing model declarations are replaced with verified native layout blocks;
the report retains the displaced external page so OCR/figure corrections are reviewable.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from app.cancellation import checkpoint
from app.core.parsing.models_detect import model_scope_markers
from app.core.parsing.pymupdf_parser import parse_pdf
from app.operators.parse_ops import ParseContext
from app.operators.structured_parse_ops import (
    LayoutParams,
    ManualPage,
    ManualPages,
    layout,
    reconcile_section_path,
)


def _declarations(page: ManualPage) -> set[tuple[str, ...]]:
    if page.blocks:
        found = {tuple(sorted(models)) for block in page.blocks if block.kind != "table_row"
                 for _, models in model_scope_markers(block.text)}
        # An explicit block annotation can preserve scope without repeating its visual header.
        found.update(tuple(sorted(block.applicable_models)) for block in page.blocks
                     if block.kind != "table_row" and block.applicable_models)
        return found
    return {tuple(sorted(models)) for _, models in model_scope_markers(page.text or "")}


def repair_manual_content(content: str, pdf_dir: Path, *, restore_model_headers: bool = True
                          ) -> tuple[str, dict[str, Any]]:
    """Return a new manual-input JSON and an auditable repair report.

    Original TOC paths win when present; TOC-less quick-start documents keep their external
    sections. Text is otherwise preserved. A cheap text check finds possible missing model
    declarations, but layout parsing must confirm they occur outside tables before fallback.
    Missing pages remain missing in this JSON: use manual.missing_pages=keep to parse them
    from the original PDF. No database, index, API, or source file is written here.
    """
    supplied = ManualPages.model_validate_json(content)
    report: dict[str, Any] = {
        "source_content_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "section_paths_repaired": [],
        "source_layout_fallbacks": [],
        "missing_pages": {},
        "manual_pages": len(supplied.pages),
    }
    by_file: dict[str, list[ManualPage]] = {}
    for page in supplied.pages:
        if Path(page.source_file).name != page.source_file:
            raise ValueError("source_file은 PDF 파일명이어야 합니다.")
        by_file.setdefault(page.source_file, []).append(page)
    repaired: list[ManualPage] = []
    for source_file, entries in by_file.items():
        checkpoint()
        path = pdf_dir / source_file
        _, native_pages = parse_pdf(path)
        native = {page.pdf_page: page for page in native_pages}
        provided = {page.pdf_page for page in entries}
        report["missing_pages"][source_file] = sorted(set(native) - provided)
        for entry in entries:
            checkpoint()
            if entry.pdf_page not in native:
                raise ValueError(f"{source_file}: PDF {entry.pdf_page}쪽이 원본 범위를 벗어납니다.")
            original = native[entry.pdf_page]
            section = reconcile_section_path(original.section_path, entry.section_path)
            update = entry.model_copy(update={"section_path": section})
            if entry.section_path != section:
                report["section_paths_repaired"].append({
                    "source_file": source_file, "pdf_page": entry.pdf_page,
                    "old": entry.section_path, "new": section,
                })
            if entry.blocks:
                update = update.model_copy(update={"blocks": [
                    block.model_copy(update={"section_path": reconcile_section_path(section, block.section_path)})
                    if block.section_path is not None else block for block in entry.blocks
                ]})
            present = _declarations(update)
            suspects = {tuple(sorted(models)) for _, models in model_scope_markers(original.text)} - present
            if restore_model_headers and suspects:
                _, structured = layout(
                    path, LayoutParams(extract_images=False, extract_links=False),
                    ParseContext(pages=range(entry.pdf_page - 1, entry.pdf_page)))
                source_page = structured[0]
                source_entry = ManualPage(source_file=source_file, pdf_page=entry.pdf_page,
                                          blocks=source_page.blocks, section_path=section)
                missing = _declarations(source_entry) - present
                if missing:
                    report["source_layout_fallbacks"].append({
                        "source_file": source_file, "pdf_page": entry.pdf_page,
                        "reason": "model_declarations_missing_from_external_content",
                        "restored_model_scopes": [list(models) for models in sorted(missing)],
                        "preserved_external_page": entry.model_dump(mode="json", exclude_none=True),
                    })
                    update = source_entry
            repaired.append(update)
    # Preserve original caller order, including interleaved PDF pages.
    ordered = {(page.source_file, page.pdf_page): page for page in repaired}
    output = ManualPages(pages=[ordered[page.source_file, page.pdf_page] for page in supplied.pages])
    return output.model_dump_json(exclude_none=True), report
