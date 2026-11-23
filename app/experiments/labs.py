"""데이터 화면(PDF·청킹·임베딩·검색)에서 저장된 결과 한 건을 연다."""
from __future__ import annotations

from app.config import Step
from app.core.parsing.pdf_assets import page_count
from app.experiments import data_versions, lab_history
from app.pipeline.offline import find_pdf

DEFAULT_PARSE = Step(op="pymupdf")


def lab_run(stage: lab_history.LabStage, kind: lab_history.HistoryKind, record_id: str, owner: str,
            pdf_page: int | None, offset: int, limit: int, filename: str | None = None) -> dict:
    if stage == "retrieval":
        return lab_history.read_run(stage, owner, kind, record_id, pdf_page, offset, limit)
    source = data_versions.VersionRef(kind=kind, record_id=record_id, filename=filename)
    result = data_versions.detail(stage, owner, source, pdf_page, offset, limit)
    if stage == "pdf" and kind == "archive" and "page_count" not in result:
        path = find_pdf(result["source_file"])
        if path is not None:
            result["page_count"] = page_count(path)
    return result
