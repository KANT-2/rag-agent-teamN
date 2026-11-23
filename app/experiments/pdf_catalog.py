"""PDF 문서 전체의 파싱 버전, 실행 상태, 동일 설정 검색."""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from app import operators
from app.config import Step, get_settings
from app.experiments import data_versions
from app.storage import db
from app.storage.artifacts import read_bytes, read_jsonl_row

PdfStatus = Literal["queued", "running", "done", "failed"]


def _private_versions(owner: str) -> list[dict]:
    return db.query("""
        SELECT 'version' AS kind, j.job_id AS record_id, json_extract(j.request, '$.filename') AS filename,
               j.created_at, j.status, j.progress, j.error, json_extract(j.request, '$.parse') AS parse,
               COALESCE(json_extract(j.progress, '$.total'), json_extract(l.inputs, '$.page_count'),
                        json_extract(l.payload, '$.document.page_count')) AS page_count
          FROM data_version_jobs j
          LEFT JOIN lab_runs l ON l.record_id=j.job_id AND l.owner=j.owner AND l.stage=j.stage
         WHERE j.owner=? AND j.stage='pdf'
        UNION ALL
        SELECT 'version', l.record_id, l.label, l.created_at, 'done', NULL, NULL,
               json_extract(l.inputs, '$.settings.parse'),
               COALESCE(json_extract(l.inputs, '$.page_count'), json_extract(l.payload, '$.document.page_count'))
          FROM lab_runs l
         WHERE l.stage='pdf' AND l.owner=? AND json_extract(l.inputs, '$.scope')='version'
               AND NOT EXISTS (SELECT 1 FROM data_version_jobs j WHERE j.job_id=l.record_id)
        UNION ALL
        SELECT 'work', o.attempt_id, COALESCE(d.key, w.source_file), COALESCE(o.started_at, o.completed_at), 'done', NULL, NULL,
               o.config, COALESCE(json_extract(d.value, '$.pages'), json_extract(o.summary, '$.pages'),
                                  json_extract(o.payload, '$.document.page_count'))
          FROM rag_work_outputs o JOIN rag_work w USING (work_id)
          LEFT JOIN json_each(o.summary, '$.documents') d ON TRUE
         WHERE w.owner=? AND o.stage='parse' AND o.completed_at IS NOT NULL
        """, (owner, owner, owner), ("progress", "parse"))


@lru_cache(maxsize=128)
def _archive_pages(db_path: Path, path: str, updated_at: str) -> int:
    # 저장 당시 문서 메타데이터가 없는 보관본의 실제 JSONL 행 수.
    return sum(bool(line.strip()) for line in read_bytes(path).splitlines())


def _shared_versions() -> list[dict]:
    rows = []
    for artifact in db.query("SELECT path, updated_at FROM artifacts WHERE category='parsed' AND work_id IS NULL"):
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
            "status": "done", "progress": None, "error": None, "parse": index.get("pipeline", {}).get("parse"),
            "page_count": count, "version": index.get("index_version") or Path(path).stem.rsplit("__", 1)[-1],
            "reusable": bool(document),
        })
    return rows


def _catalog(owner: str) -> list[dict]:
    return sorted(_private_versions(owner) + _shared_versions(),
                  key=lambda row: (row["created_at"] or "", row["record_id"]), reverse=True)


def _parser_label(name: str) -> str:
    try:
        return operators.get("parse", name).label
    except KeyError:
        return name


def _present(row: dict) -> dict:
    parser = (row["parse"] or {}).get("op")
    return {
        "record_id": row["record_id"], "kind": row["kind"], "filename": row["filename"],
        "version": row.get("version", row["record_id"]), "parser": parser,
        "parser_label": _parser_label(parser) if parser else None, "created_at": row["created_at"],
        "parse": row["parse"],
        "status": row["status"], "page_count": row["page_count"], "progress": row["progress"], "error": row["error"],
        "reusable": row["status"] == "done" and row.get("reusable", True),
    }


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def list_versions(owner: str, *, offset: int, limit: int, search: str = "", parser: str | None = None,
                  status: PdfStatus | None = None, reusable: bool = False, created_after: datetime | None = None,
                  created_before: datetime | None = None) -> dict:
    after = _utc(created_after) if created_after else None
    before = _utc(created_before) if created_before else None
    if after and before and after >= before:
        raise ValueError("생성 기간의 시작일과 종료일을 확인하세요.")
    rows = [_present(row) for row in _catalog(owner)]
    query = search.strip().casefold()

    def matches(row: dict) -> bool:
        if reusable and not row["reusable"]:
            return False
        if status and row["status"] != status:
            return False
        if parser and row["parser"] != parser:
            return False
        if query and not any(query in (row[key] or "").casefold() for key in ("filename", "parser", "parser_label", "version")):
            return False
        if after or before:
            if not row["created_at"]:
                return False
            timestamp = _utc(datetime.fromisoformat(row["created_at"]))
            if (after and timestamp < after) or (before and timestamp >= before):
                return False
        return True

    records = [row for row in rows if matches(row)]
    return {
        "records": records[offset:offset + limit],
        "total": len(records),
        "active": any(row["status"] in ("queued", "running") for row in rows),
        "parsers": [{"name": name, "label": _parser_label(name)} for name in sorted({row["parser"] for row in rows if row["parser"]})],
    }


def same_settings(req: data_versions.ParseVersion, owner: str) -> dict:
    wanted = data_versions.normalize_parse(req.parse)
    documents = {}
    for row in _catalog(owner):
        parse = row["parse"] or {}
        if row["status"] != "done" or parse.get("op") != wanted.op or row["filename"] in documents:
            continue
        try:
            same = data_versions.normalize_parse(Step.model_validate(parse)) == wanted
        except (KeyError, ValueError):
            continue
        if same:
            documents[row["filename"]] = _present(row)
    return {"documents": list(documents.values()), "selected": documents.get(req.filename)}
