"""Validate import identity and retain review signals without rewriting page content."""
from __future__ import annotations

import hashlib
import json

from app.core.parsing.models_detect import find_models
from app.core.parsing.structured import render_blocks
from app.schemas.models import Document, DocumentPage, ParsingProvenance, ParsingWarning


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_source_sha256(document: Document, declared: str | None, *, pdf_page: int) -> None:
    if declared is not None and declared != document.sha256:
        raise ValueError(f"{document.source_file}: PDF {pdf_page}쪽의 source_sha256이 원본 PDF와 다릅니다.")


def manual_provenance(document: Document, page: DocumentPage, supplied: ParsingProvenance
                      ) -> ParsingProvenance:
    """Retain only supplied model/prompt claims; record the actual local content hashes."""
    validate_source_sha256(document, supplied.source_sha256, pdf_page=page.pdf_page)
    blocks = json.dumps([block.model_dump(mode="json") for block in page.blocks],
                        ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return supplied.model_copy(update={
        "source_sha256": document.sha256,
        "native_text_sha256": text_sha256(page.raw_text),
        "refined_text_sha256": text_sha256(page.text),
        "blocks_sha256": text_sha256(blocks),
    })


def audit_page(document: Document, page: DocumentPage) -> DocumentPage:
    """Check saved external pages; warnings are neither corrections nor quality scores.

    text and blocks can legitimately differ in Markdown formatting. A difference is
    therefore reviewable metadata, never a reason to overwrite a visual/table repair.
    """
    if page.parsing_provenance is not None:
        validate_source_sha256(document, page.parsing_provenance.source_sha256, pdf_page=page.pdf_page)
    restoration = (page.import_metadata or {}).get("legacy_fields", {}).get("restoration") or {}
    validate_source_sha256(document, restoration.get("source_sha256"), pdf_page=page.pdf_page)
    for key, expected in (("source_file", page.source_file), ("pdf_page", page.pdf_page)):
        if key in restoration and restoration[key] != expected:
            raise ValueError(f"{page.source_file}: PDF {page.pdf_page}쪽의 restoration.{key}가 페이지와 다릅니다.")

    warnings = list(page.fidelity_warnings)

    def warn(code: str, message: str, models: list[str] | None = None) -> None:
        warning = ParsingWarning(code=code, message=message, models=models or [])
        if warning not in warnings:
            warnings.append(warning)

    if page.blocks:
        indexed = render_blocks(page.blocks)
        if page.text != indexed:
            warn("text_blocks_mismatch", "페이지 본문과 블록의 검색 표현이 다릅니다. 서식 차이일 수 있으며 의미 손실 판정은 아닙니다.")
        represented = set(find_models(indexed)) | {model for block in page.blocks
                                                   for model in block.applicable_models or []}
        missing = sorted(set(find_models(page.text)) - represented)
        if missing:
            warn("text_models_missing_from_blocks", "페이지 본문에 있는 모델명이 블록 본문과 적용 모델에서 확인되지 않습니다.", missing)
    if any(not any(str(cell or "").strip() for row in table.rows for cell in row) for table in page.tables):
        warn("empty_table", "값이 없는 표가 있습니다. 빈 입력 양식인지 추출 누락인지 원본을 확인하세요.")
    if restoration.get("content_markdown") is not None and restoration["content_markdown"] != page.text:
        warn("restoration_text_mismatch", "보존된 복원본과 현재 페이지 본문이 다릅니다. 두 표현을 모두 유지했습니다.")
    return page.model_copy(update={"fidelity_warnings": warnings})
