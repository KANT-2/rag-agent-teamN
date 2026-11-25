"""PDF 문서 전체의 파싱 버전, 실행 상태, 동일 설정 검색."""
from __future__ import annotations

from sqlalchemy import select
from app.storage.models import Artifact, RagWork, WorkOutput
from app.experiments import version_aliases
from app.experiments.catalog import version_jobs

from datetime import datetime
from functools import lru_cache
from pathlib import Path

from app.config import Step, get_settings
from sqlalchemy.exc import NoResultFound
from app.experiments import data_versions
from app.experiments.catalog import newest_first, operator_label, page
from app.storage import db
from app.storage.artifacts import read_bytes, read_jsonl_row
from app.storage.status import JobStatus


def _private_versions(owner: str) -> list[dict]:
    records = []
    for job in version_jobs("pdf", owner):
        records.append({"kind": "version", "record_id": job["job_id"], "filename": job["payload"]["filename"],
            "created_at": job["created_at"], "status": job["status"], "progress": job["progress"], "error": job["error"],
            "parse": job["payload"]["parse"], "page_count": (job["progress"] or {}).get("total")
            or (job["inputs"] or {}).get("page_count")})
    outputs = db.rows(select(WorkOutput.attempt_id, WorkOutput.started_at, WorkOutput.config, WorkOutput.summary, RagWork.source_file)
        .join(RagWork, RagWork.work_id == WorkOutput.work_id).where(RagWork.owner == owner, WorkOutput.stage == "parse"))
    for output in outputs:
        documents = output["summary"].get("documents")
        if documents is None:
            documents = {output["source_file"]: output["summary"]}
        for filename, document in documents.items():
            records.append({"kind": "work", "record_id": output["attempt_id"], "filename": filename,
                "created_at": output["started_at"], "status": JobStatus.DONE, "progress": None, "error": None,
                "parse": output["config"], "page_count": document["pages"]})
    return records


@lru_cache(maxsize=128)
def _archive_pages(db_path: Path, path: str, updated_at: str) -> int:
    # 저장 당시 문서 메타데이터가 없는 보관본의 실제 JSONL 행 수.
    return sum(bool(line.strip()) for line in read_bytes(path).splitlines())


def _shared_versions() -> list[dict]:
    rows = []
    for artifact in db.rows(select(Artifact.path, Artifact.updated_at).where(Artifact.category == "parsed", Artifact.work_id.is_(None))):
        path, updated = artifact["path"], artifact["updated_at"]
        index = data_versions.archive_pdf_index(path)
        document = data_versions.archive_pdf_document(index, path)
        source = document or read_jsonl_row(path, 0) or {}
        count = document.get("page_count")
        if count is None:
            count = _archive_pages(get_settings().db_path, path, updated)
        rows.append({
            "kind": "archive", "record_id": path,
            "filename": source.get("source_file") or Path(path).stem.rsplit("__", 1)[0] + ".pdf",
            "created_at": index.get("created_at") or updated,
            "status": JobStatus.DONE, "progress": None, "error": None, "parse": index.get("pipeline", {}).get("parse"),
            "page_count": count, "version": index.get("index_version") or Path(path).stem.rsplit("__", 1)[-1],
            "reusable": bool(document),
        })
    return rows


def catalog_records(owner: str) -> list[dict]:
    return version_aliases.attach([_present(row) for row in newest_first(_private_versions(owner) + _shared_versions())], owner, "pdf")


def _present(row: dict) -> dict:
    parser = (row["parse"] or {}).get("op")
    return {
        "record_id": row["record_id"], "kind": row["kind"], "filename": row["filename"],
        "version": row.get("version", row["record_id"]), "parser": parser,
        "parser_label": operator_label("parse", parser) if parser else None, "created_at": row["created_at"],
        "parse": row["parse"],
        "status": row["status"], "page_count": row["page_count"], "progress": row["progress"], "error": row["error"],
        "reusable": row["status"] == JobStatus.DONE and row.get("reusable", True),
    }


def list_versions(owner: str, *, offset: int, limit: int, search: str = "", parser: str | None = None,
                  status: JobStatus | None = None, reusable: bool = False, created_after: datetime | None = None,
                  created_before: datetime | None = None) -> dict:
    rows = catalog_records(owner)
    result = page(rows, offset=offset, limit=limit, search=search, status=status, created_after=created_after,
                  created_before=created_before,
                  searchable=lambda row: (row[key] for key in ("filename", "parser", "parser_label", "version")),
                  keep=lambda row: (not reusable or row["reusable"]) and (not parser or row["parser"] == parser))
    names = sorted({row["parser"] for row in rows if row["parser"]})
    return {**result, "records": [_listed(row) for row in result["records"]],
            "parsers": [{"name": name, "label": operator_label("parse", name)} for name in names]}


def _listed(row: dict) -> dict:
    # 실패한 버전은 '다시 파싱'이 저장된 설정을 그대로 대화상자에 채우므로 원래 설정을 둔다.
    if row["status"] == JobStatus.FAILED:
        return row
    return {**row, "parse": data_versions.display_parse(row["parse"])}


def same_settings(req: data_versions.ParseVersion, owner: str) -> dict:
    wanted = data_versions.normalize_parse(req.parse)
    documents = {}
    for row in catalog_records(owner):
        parse = row["parse"] or {}
        if row["status"] != JobStatus.DONE or parse.get("op") != wanted.op or row["filename"] in documents:
            continue
        try:
            same = data_versions.normalize_parse(Step.model_validate(parse)) == wanted
        except (NoResultFound, ValueError):
            continue
        if same:
            documents[row["filename"]] = _listed(row)
    return {"documents": list(documents.values()), "selected": documents.get(req.filename)}
