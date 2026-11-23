"""검색 실행 목록, 동일 요청 확인, 저장된 결과와 입력 버전."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from app.experiments import data_versions, lab_history
from app.storage import db

SearchStatus = Literal["queued", "running", "done", "failed"]
SEARCH_METHODS = {"bm25": "BM25", "dense": "벡터 검색", "hybrid": "하이브리드", "fusion": "퓨전", "rerank": "재정렬"}


def _rows(owner: str) -> list[dict]:
    return db.query(f"""
        SELECT 'preview' AS kind, j.job_id AS record_id, json_extract(j.request, '$.question') AS question,
               j.created_at, j.status, j.progress, j.error,
               COALESCE(l.inputs, j.request) AS inputs, json_extract(l.inputs, '$.hit_count') AS hit_count, NULL AS step
          FROM data_version_jobs j
          LEFT JOIN lab_runs l ON l.record_id=j.job_id AND l.owner=j.owner AND l.stage=j.stage
         WHERE j.owner=? AND j.stage='retrieval'
        UNION ALL
        SELECT 'preview', lab_runs.record_id, lab_runs.label, lab_runs.created_at, 'done', NULL, NULL, lab_runs.inputs,
               COALESCE(json_extract(lab_runs.inputs, '$.hit_count'), json_extract(r.summary, '$.n_results'),
                        json_array_length(lab_runs.payload, '$.retrieval')), NULL
          FROM lab_runs LEFT JOIN runs r ON r.result_path=lab_runs.result_path
         WHERE lab_runs.owner=? AND lab_runs.stage='retrieval' AND {lab_history.VISIBLE_PREVIEW}
               AND NOT EXISTS (SELECT 1 FROM data_version_jobs j WHERE j.job_id=lab_runs.record_id)
        UNION ALL
        SELECT 'work', o.attempt_id, {lab_history.WORK_QUESTION}, COALESCE(o.started_at, o.completed_at), 'done', NULL, NULL,
               o.inputs, json_array_length(o.payload, '$.rows'), o.stage
          FROM rag_work_outputs o JOIN rag_work w USING (work_id)
         WHERE w.owner=? AND o.stage IN ('dense','bm25','fusion','rerank') AND o.completed_at IS NOT NULL
        UNION ALL
        SELECT 'archive', r.run_id, r.question, r.created_at, 'done', NULL, NULL,
               json_object('index_version', r.index_version), json_extract(r.summary, '$.n_results'), NULL
          FROM runs r WHERE {lab_history.ARCHIVED_SEARCH}
        ORDER BY created_at DESC, record_id DESC
        """, (owner, owner, owner), ("inputs", "progress"))


def _work_source(inputs: dict, step: str) -> dict | None:
    parent = {"bm25": ("chunking", "chunking"), "dense": ("embedding", "embed")}.get(step)
    if parent and inputs.get(parent[1]):
        return {"stage": parent[0], "kind": "work", "record_id": inputs[parent[1]]}
    return None


def _present(row: dict) -> dict:
    inputs = row["inputs"] or {}
    settings = inputs.get("settings") or {}
    source = next(iter(inputs.get("parents") or []), None)
    method = settings.get("method") or (inputs.get("quick") or {}).get("method")
    if row["step"]:
        method = row["step"]
        source = _work_source(inputs, row["step"])
    elif not source and inputs.get("stage") in ("chunking", "embedding") and inputs.get("source"):
        source = {"stage": inputs["stage"], **inputs["source"]}
    if source and not method:
        method = "bm25" if source["stage"] == "chunking" else "dense"
    if not source and inputs.get("index_version"):
        source = {"stage": "index", "kind": "index", "record_id": inputs["index_version"]}
    request = {key: inputs.get(key) for key in ("top_k", "level", "index")} if inputs.get("source") else None
    return {
        "kind": row["kind"], "record_id": row["record_id"], "version": row["record_id"],
        "question": row["question"], "source": source, "method": method,
        "method_label": SEARCH_METHODS.get(method, method),
        "created_at": row["created_at"], "status": row["status"], "hit_count": row["hit_count"],
        "progress": row["progress"], "error": row["error"], "request": request,
    }


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def list_searches(owner: str, *, offset: int, limit: int, search: str = "", method: str | None = None,
                  status: SearchStatus | None = None, source_stage: str | None = None,
                  created_after: datetime | None = None, created_before: datetime | None = None) -> dict:
    after = _utc(created_after) if created_after else None
    before = _utc(created_before) if created_before else None
    if after and before and after >= before:
        raise ValueError("생성 기간의 시작일과 종료일을 확인하세요.")
    rows = [_present(row) for row in _rows(owner)]
    query = search.strip().casefold()

    def matches(row: dict) -> bool:
        source = row["source"] or {}
        if status and row["status"] != status or method and row["method"] != method:
            return False
        if source_stage and source.get("stage") != source_stage:
            return False
        if query and not any(query in value.casefold() for value in (
            row["question"] or "", source.get("record_id", ""), row["version"], row["method_label"] or "",
        )):
            return False
        if after or before:
            if not row["created_at"]:
                return False
            stamp = _utc(datetime.fromisoformat(row["created_at"]))
            if (after and stamp < after) or (before and stamp >= before):
                return False
        return True

    records = [row for row in rows if matches(row)]
    methods = sorted({row["method"] for row in rows if row["method"]})
    return {
        "records": records[offset:offset + limit], "total": len(records),
        "active": any(row["status"] in ("queued", "running") for row in rows),
        "methods": [{"name": name, "label": SEARCH_METHODS.get(name, name)} for name in methods],
    }


def same_search(req: data_versions.VersionSearch, owner: str) -> dict:
    question = req.question.strip()
    if not question:
        raise ValueError("질문을 입력하세요.")
    for row in _rows(owner):
        if row["kind"] != "preview" or row["status"] != "done":
            continue
        inputs = row["inputs"] or {}
        if (inputs.get("question"), inputs.get("stage"), inputs.get("source"), inputs.get("top_k"),
                inputs.get("level"), inputs.get("index")) == (
                question, req.stage, req.source.model_dump(), req.top_k, req.level, req.index):
            return {"selected": _present(row)}
    return {"selected": None}


def _version_metadata(owner: str, stage: str, record_id: str) -> dict:
    rows = db.query(
        f"SELECT label, json_extract(inputs, '$.parents') AS parents FROM lab_runs "
        f"WHERE owner=? AND stage=? AND record_id=? AND {lab_history.DOCUMENT_VERSION} "
        f"AND {lab_history.VISIBLE_PREVIEW}", (owner, stage, record_id), ("parents",),
    )
    return rows[0] if rows else {}


def _work_pdf(owner: str, record_id: str) -> dict | None:
    row = db.get_conn().execute("""
        SELECT pw.source_file, p.attempt_id, json_extract(p.summary, '$.documents') AS documents
          FROM rag_work_outputs o JOIN rag_work w ON w.work_id=o.work_id
          JOIN rag_work_outputs p ON p.stage='parse' AND p.completed_at IS NOT NULL
           AND p.attempt_id=CASE WHEN o.stage='parse' THEN o.attempt_id ELSE json_extract(o.inputs, '$.parse') END
          JOIN rag_work pw ON pw.work_id=p.work_id AND pw.owner=w.owner
         WHERE w.owner=? AND o.attempt_id=?
        """, (owner, record_id)).fetchone()
    return dict(row) if row else None


def _archive_sources(paths: list[str], hits: list[dict]) -> dict:
    # Shared parses use the document ID stored in each search hit as their artifact key.
    paths_by_document = {Path(path).stem.rsplit("__", 1)[0]: path for path in paths}
    return {hit["source_file"]: {"kind": "archive", "record_id": path}
            for hit in hits if hit.get("source_file") and (path := paths_by_document.get(hit.get("document_id")))}


def _pdf_sources(owner: str, source: dict | None, hits: list[dict]) -> dict:
    filenames = {hit["source_file"] for hit in hits if hit.get("source_file")}
    if not source or not filenames:
        return {}
    if source.get("stage") == "embedding" and source["kind"] == "version":
        meta = _version_metadata(owner, "embedding", source["record_id"])
        source = next((parent for parent in meta.get("parents") or [] if parent.get("stage") == "chunking"), None)
        if not source:
            return {}
    kind, record_id = source["kind"], source["record_id"]
    if kind == "index":
        return _archive_sources(data_versions._archive_paths(record_id), hits)
    if kind == "work":
        work = _work_pdf(owner, record_id)
        if not work:
            return {}
        documents = json.loads(work["documents"]) if work["documents"] else [work["source_file"]]
        return {name: {"kind": "work", "record_id": work["attempt_id"]}
                for name in documents if name in filenames and name == source.get("filename", name)}
    if kind == "version" and source.get("stage") == "chunking":
        meta = _version_metadata(owner, "chunking", record_id)
        parent = next((item for item in meta.get("parents") or [] if item.get("stage") == "pdf"), None)
        return _pdf_sources(owner, parent, hits)
    if kind == "version" and source.get("stage") == "pdf":
        name = _version_metadata(owner, "pdf", record_id).get("label")
        return {name: {"kind": "version", "record_id": record_id}} if name in filenames else {}
    if kind == "archive" and source.get("stage") == "pdf":
        row = db.get_conn().execute(
            f"SELECT path FROM artifacts WHERE path=? AND {lab_history.ARCHIVED_PDF}", (record_id,),
        ).fetchone()
        return _archive_sources([row["path"]], hits) if row else {}
    return {}


def result(owner: str, ref: data_versions.VersionRef) -> dict:
    response = lab_history.read_run("retrieval", owner, ref.kind, ref.record_id, None, 0, 500)
    content = response["result"]
    parent = next(iter(response.get("parents") or []), None)
    if ref.kind == "work":
        origin = {"stage": "retrieval", "kind": "work", "record_id": ref.record_id}
        pdf_sources = _pdf_sources(owner, origin, content["rows"]) or _pdf_sources(owner, parent, content["rows"])
        return {
            "search": {"question": response["question"], "retrieval": content["rows"],
                       "trace_id": content.get("trace_id"), "index_version": content.get("index_version")},
            "source": parent, "settings": {"method": response["step"], "config": content["config"]},
            "pdf_sources": pdf_sources,
        }
    source = content.get("source") or parent
    if source is None and content.get("index_version"):
        source = {"stage": "index", "kind": "index", "record_id": content["index_version"]}
    settings = response.get("settings") or {}
    if not settings:
        config = content.get("config") or {}
        quick = (response.get("inputs") or {}).get("quick") or {}
        settings = {**quick, **{key: config[key] for key in ("query", "query_embedding", "retrieval", "post") if key in config}}
    return {"search": content, "source": source, "settings": settings,
            "pdf_sources": _pdf_sources(owner, source, content.get("retrieval") or [])}
