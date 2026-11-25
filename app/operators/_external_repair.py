"""Reconcile external parsing against the original PDFs without replacing its body.

Repairs are insert-only: a missing model header is restored only beside a unique,
PDF-confirmed body anchor. Refined OCR, symbols and figure explanations remain intact.
Ambiguous alignment is reported for review instead of falling back to a whole page.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from collections.abc import Callable
from collections import Counter
from typing import Any

from app.cancellation import checkpoint
from app.policies.brother_models import model_scope_markers
from app.core.parsing.pymupdf_parser import parse_pdf
from app.core.parsing.structured import render_blocks
from app.operators.parse_ops import ParseContext
from app.operators.structured_parse_ops import (
    LayoutParams, ManualPage, ManualPages, layout, reconcile_section_path,
)
from app.schemas.models import ContentBlock


ScopeDetector = Callable[[str], list[tuple[int, list[str]]]]


def _declarations(page: ManualPage, scope_detector: ScopeDetector = model_scope_markers) -> set[tuple[str, ...]]:
    if page.blocks:
        found = {tuple(sorted(models)) for block in page.blocks if block.kind != "table_row"
                 for _, models in scope_detector(block.text)}
        found.update(tuple(sorted(block.applicable_models)) for block in page.blocks
                     if block.kind != "table_row" and block.applicable_models)
        return found
    return {tuple(sorted(models)) for _, models in scope_detector(page.text or "")}


def _covered(models: tuple[str, ...], declarations: set[tuple[str, ...]]) -> bool:
    # A wrapped native heading may be several PDF text blocks while the external
    # refinement correctly joins it. Different grouping warrants review, not deletion.
    return any(set(models) <= set(declared) for declared in declarations)


def _compact(text: str) -> tuple[str, list[int]]:
    """Ignore formatting/spacing for alignment, retaining exact original offsets."""
    chars, positions = [], []
    for index, char in enumerate(text):
        numeric_punctuation = False
        if char in "+-−±.,:/%°<>=≤≥()":
            left = text[:index].rstrip()
            right = text[index + 1:].lstrip()
            numeric_punctuation = bool((left and left[-1].isdigit()) or (right and right[0].isdigit()))
        if char.isalnum() or numeric_punctuation:
            normalized = "-" if char == "−" else char.casefold()
            chars.extend(normalized)
            positions.extend([index] * len(normalized))
    return "".join(chars), positions


def _positions(haystack: str, needle: str) -> list[int]:
    found, start = [], 0
    while needle and (at := haystack.find(needle, start)) >= 0:
        found.append(at)
        start = at + 1
    return found


def _insert_headers(entry: ManualPage, source_blocks: list[ContentBlock],
                    missing: set[tuple[str, ...]], scope_detector: ScopeDetector) -> tuple[ManualPage, list[dict], list[dict]]:
    text = render_blocks(entry.blocks) if entry.blocks else (entry.text or "")
    external_markers = [(offset, tuple(sorted(models))) for offset, models in scope_detector(text)]
    native_markers = [(index, offset, tuple(sorted(models))) for index, block in enumerate(source_blocks)
                      if block.kind != "table_row" for offset, models in scope_detector(block.text)]
    edits, unresolved = [], []
    seen = set()
    for ordinal, (block_index, native_offset, models) in enumerate(native_markers):
        if models not in missing or (block_index, models) in seen:
            continue
        seen.add((block_index, models))
        detail = {"models": list(models), "native_block": block_index, "native_offset": native_offset}
        # Existing model boundaries disambiguate repeated steps on the same page.
        lower, upper = 0, len(text)
        for _, _, preceding in reversed(native_markers[:ordinal]):
            matches = [offset for offset, scope in external_markers if scope == preceding]
            if len(matches) == 1:
                lower = matches[0]
                break
        for _, _, following in native_markers[ordinal + 1:]:
            matches = [offset for offset, scope in external_markers if scope == following]
            if len(matches) == 1:
                upper = matches[0]
                break
        following_marker = native_markers[ordinal + 1] if ordinal + 1 < len(native_markers) else None
        next_boundary = following_marker[0] if following_marker else len(source_blocks)
        block_text = source_blocks[block_index].text
        scope_end = following_marker[1] if following_marker and next_boundary == block_index else len(block_text)
        lines = block_text[native_offset:scope_end].splitlines(keepends=True)
        header_count = 1
        while (header_count < len(lines) and lines[header_count - 1].rstrip().endswith("/")
               and scope_detector(lines[header_count])):
            header_count += 1
        header = "".join(lines[:header_count]).rstrip("\r\n")
        # The first body line may share a PDF text block with the header. Do not
        # skip it or move the restored boundary to a later paragraph.
        body_texts = ["".join(lines[header_count:]),
                      *(block.text for block in source_blocks[block_index + 1:next_boundary])]
        anchor_lines = []
        for line in (line.strip() for text in body_texts for line in text.splitlines() if line.strip()):
            anchor_lines.append(line)
            if len(_compact("\n".join(anchor_lines))[0]) >= 8:
                break
        anchor = "\n".join(anchor_lines)
        needle = _compact(anchor)[0]
        compact, offsets = _compact(text[lower:upper])
        matches = _positions(compact, needle)
        if not needle or len(matches) != 1 or lower >= upper:
            unresolved.append({**detail, "reason": "body_anchor_not_unique",
                               "anchor": anchor, "matches": len(matches)})
            continue
        at = lower + offsets[matches[0]]
        line_start = text.rfind("\n", 0, at) + 1
        if any(char.isalnum() for char in text[line_start:at]):
            unresolved.append({**detail, "reason": "body_anchor_inside_external_paragraph",
                               "anchor": anchor})
            continue
        # In block input, retain every original block, its type and annotations.
        block_position = None
        if entry.blocks:
            cursor = 0
            for index, block in enumerate(entry.blocks):
                piece = render_blocks([block])
                if cursor <= at < cursor + len(piece):
                    prefix = text[cursor:line_start]
                    if prefix.strip() or (block.applicable_models is not None
                                          and set(block.applicable_models) != set(models)):
                        break
                    block_position = index
                    break
                cursor += len(piece) + 2
            if block_position is None:
                unresolved.append({**detail, "reason": "body_anchor_not_at_unannotated_block_start",
                                   "anchor": anchor})
                continue
        edits.append({**detail, "offset": line_start, "block_position": block_position,
                      "header": header, "anchor": anchor})

    by_offset: dict[int, list[dict]] = {}
    for edit in edits:
        by_offset.setdefault(edit["offset"], []).append(edit)
    for offset, collisions in by_offset.items():
        if len(collisions) > 1:
            unresolved.extend({**edit, "reason": "conflicting_model_headers_at_same_anchor"}
                              for edit in collisions)
    known = {models for _, _, models in native_markers}
    unresolved.extend({"models": list(models), "reason": "missing_source_header_boundary"}
                      for models in sorted(missing - known))
    if unresolved:
        # A partial restoration could incorrectly propagate one scope into an
        # unresolved following scope. Treat the page's boundaries atomically.
        unresolved.extend({**edit, "reason": "scope_boundary_set_incomplete"} for edit in edits
                          if len(by_offset[edit["offset"]]) == 1)
        edits = []

    if entry.blocks:
        blocks = list(entry.blocks)
        for edit in sorted(edits, key=lambda item: item["block_position"], reverse=True):
            blocks.insert(edit["block_position"], ContentBlock(
                kind="heading", text=edit["header"], applicable_models=edit["models"],
                section_path=entry.section_path))
        changes: dict[str, Any] = {"blocks": blocks}
        if entry.text is not None:
            changes["text"] = render_blocks(blocks)
    else:
        for edit in sorted(edits, key=lambda item: item["offset"], reverse=True):
            text = text[:edit["offset"]] + edit["header"] + "\n\n" + text[edit["offset"]:]
        changes = {"text": text}
    return entry.model_copy(update=changes), edits, unresolved


def repair_manual_content(content: str, pdf_dir: Path, *, restore_model_headers: bool = True,
                          scope_detector: ScopeDetector = model_scope_markers
                          ) -> tuple[str, dict[str, Any]]:
    """Return a new manual-input JSON and an auditable, insert-only repair report.

    Original TOC paths win when present; TOC-less documents keep external sections.
    Missing pages stay absent from this JSON; manual.missing_pages=keep covers them
    from the PDF. No database, index, API, or source file is written here.
    """
    supplied = ManualPages.model_validate_json(content)
    report: dict[str, Any] = {
        "repair_version": "preserve-external-body-v2",
        "source_content_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "source_pdfs": {},
        "section_paths_repaired": [],
        "source_layout_fallbacks": [],  # Kept for readers of the previous report schema.
        "model_headers_restored": [],
        "model_scope_review": [],
        "external_body_replacements": 0,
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
        document, native_pages = parse_pdf(path)
        report["source_pdfs"][source_file] = document.sha256
        native = {page.pdf_page: page for page in native_pages}
        provided = {page.pdf_page for page in entries}
        report["missing_pages"][source_file] = sorted(set(native) - provided)
        for entry in entries:
            checkpoint()
            if entry.pdf_page not in native:
                raise ValueError(f"{source_file}: PDF {entry.pdf_page}쪽이 원본 범위를 벗어납니다.")
            original = native[entry.pdf_page]
            location = {"source_file": source_file, "pdf_page": entry.pdf_page}
            section = reconcile_section_path(original.section_path, entry.section_path)
            update = entry.model_copy(update={"section_path": section})
            if entry.section_path != section:
                report["section_paths_repaired"].append({
                    **location, "old": entry.section_path, "new": section,
                })
            if entry.blocks:
                update = update.model_copy(update={"blocks": [
                    block.model_copy(update={"section_path": reconcile_section_path(section, block.section_path)})
                    if block.section_path is not None else block for block in entry.blocks
                ]})
            present = _declarations(update, scope_detector)
            external_text = render_blocks(update.blocks) if update.blocks else (update.text or "")
            external_counts = Counter(tuple(sorted(models)) for _, models in scope_detector(external_text))
            native_counts = Counter(tuple(sorted(models)) for _, models in scope_detector(original.text))
            suspects = set(native_counts) - present
            repeated_suspects = {models for models, count in native_counts.items()
                                 if count > 1 and count > external_counts[models]}
            if restore_model_headers and (suspects or repeated_suspects):
                _, structured = layout(
                    path, LayoutParams(extract_images=False, extract_links=False),
                    ParseContext(pages=range(entry.pdf_page - 1, entry.pdf_page)))
                source_page = structured[0]
                source_entry = ManualPage(source_file=source_file, pdf_page=entry.pdf_page,
                                          blocks=source_page.blocks, section_path=section)
                declarations = _declarations(source_entry, scope_detector)
                regrouped = {models for models in declarations - present if _covered(models, present)}
                if regrouped:
                    report["model_scope_review"].append({
                        **location, "reason": "different_header_grouping_external_body_preserved",
                        "native_scopes": [list(models) for models in sorted(regrouped)],
                    })
                source_sequence = [tuple(sorted(models)) for block in source_page.blocks
                                   if block.kind != "table_row" for _, models in scope_detector(block.text)]
                source_counts = Counter(source_sequence)
                repeats = [{"models": list(models), "native_occurrences": count,
                            "external_occurrences": external_counts[models]}
                           for models, count in source_counts.items()
                           if count > 1 and count > external_counts[models]]
                if repeats:
                    report["model_scope_review"].append({
                        **location, "reason": "repeated_scope_occurrences_require_review", "scopes": repeats})
                missing = {models for models in declarations if not _covered(models, present)}
                if missing and not repeats:
                    update, edits, unresolved = _insert_headers(update, source_page.blocks, missing, scope_detector)
                    report["model_headers_restored"].extend({**location, **edit} for edit in edits)
                    report["model_scope_review"].extend({**location, **issue} for issue in unresolved)
            repaired.append(update)
    ordered = {(page.source_file, page.pdf_page): page for page in repaired}
    output = ManualPages(pages=[ordered[page.source_file, page.pdf_page] for page in supplied.pages])
    return output.model_dump_json(exclude_none=True), report
