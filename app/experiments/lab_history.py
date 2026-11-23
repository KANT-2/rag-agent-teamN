"""Saved executions displayed by the four document analysis tools."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from app.experiments import workbench
from app.observability.tracer import new_id
from app.schemas.models import utcnow
from app.storage import db
from app.storage.artifacts import read_json, read_jsonl_row

LabStage = Literal["pdf", "chunking", "embedding", "retrieval"]
HistoryKind = Literal["preview", "work", "archive", "version", "index"]
WORK_STAGES = {"pdf": ("parse",), "chunking": ("chunking",), "embedding": ("embed",),
               "retrieval": ("dense", "bm25", "fusion", "rerank")}
WORK_JOIN = """
    FROM rag_work_outputs AS o
    JOIN rag_work AS w ON w.work_id=o.work_id
"""
WORK_QUESTION = """COALESCE((SELECT json_extract(q.payload, '$.query.raw_question')
    FROM rag_work_outputs q WHERE q.attempt_id=json_extract(o.inputs, '$.query')), w.question)"""
ARCHIVED_SEARCH = """
    r.experiment_id IS NULL AND r.status='ok' AND r.result_path IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM work_traces p WHERE p.trace_id=r.trace_id)
    AND json_extract(r.summary, '$.validation') IS NULL
    AND NOT EXISTS (SELECT 1 FROM lab_runs AS l WHERE l.result_path=r.result_path)
"""
ARCHIVED_PDF = "category='parsed' AND work_id IS NULL"
VISIBLE_PREVIEW = """
    NOT EXISTS (
        SELECT 1 FROM artifacts a JOIN rag_work w ON w.work_id=a.work_id
        WHERE a.path=lab_runs.result_path AND w.owner<>lab_runs.owner
    )
"""
DOCUMENT_VERSION = "COALESCE(json_extract(inputs, '$.scope') = 'version', 0)"


def save(stage: LabStage, owner: str, label: str, inputs: dict, result: dict | None = None,
         result_path: str | None = None, *, record_id: str | None = None) -> str:
    record_id = record_id or new_id("lab")
    payload = db.dumps(result) if result is not None else None
    db.get_conn().execute(
        "INSERT INTO lab_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (record_id, stage, owner, label[:240], utcnow().isoformat(), db.dumps(inputs), payload, result_path),
    )
    return record_id


def _work_where(stage: LabStage) -> str:
    return f"w.owner=? AND o.stage IN ({','.join('?' for _ in WORK_STAGES[stage])})"


def list_runs(stage: LabStage, owner: str, offset: int, limit: int, *, reusable_pdf: bool = False) -> dict:
    query = [
        f"SELECT CASE WHEN {DOCUMENT_VERSION} THEN 'version' ELSE 'preview' END AS kind, "
        "record_id, label, created_at, stage AS step FROM lab_runs "
        f"WHERE owner=? AND stage=? AND {VISIBLE_PREVIEW}" + (f" AND {DOCUMENT_VERSION}" if reusable_pdf else ""),
        f"SELECT 'work', o.attempt_id, w.name || ' · ' || w.source_file, o.completed_at, o.stage"
        f" {WORK_JOIN} WHERE {_work_where(stage)}",
    ]
    if stage == "pdf":
        query.append(f"SELECT 'archive', path, path, updated_at, 'parse' FROM artifacts WHERE {ARCHIVED_PDF}")
    elif stage in ("chunking", "embedding"):
        artifact = "chunks.jsonl" if stage == "chunking" else "vectors.npy"
        query.append(
            f"SELECT 'index', index_version, index_version, created_at, '{stage}' FROM index_versions "
            "WHERE work_id IS NULL AND status='ready' "
            f"AND EXISTS (SELECT 1 FROM artifacts WHERE path='indexes/' || index_version || '/{artifact}')"
            + (" AND embedding_dim > 0" if stage == "embedding" else "")
        )
    elif stage == "retrieval":
        query.append(f"SELECT 'archive', r.run_id, r.question, r.created_at, 'retrieval' FROM runs AS r WHERE {ARCHIVED_SEARCH}")
    combined = " UNION ALL ".join(query)
    rows = db.query(
        f"SELECT * FROM ({combined}) ORDER BY created_at DESC, record_id DESC LIMIT ? OFFSET ?",
        (owner, stage, owner, *WORK_STAGES[stage], limit + 1, offset),
    )
    for row in rows[:limit]:
        if stage == "pdf" and row["kind"] == "archive":
            first = read_jsonl_row(row["record_id"], 0) or {}
            row["label"] = first.get("source_file") or Path(row["record_id"]).name
    return {"records": rows[:limit], "has_more": len(rows) > limit}


def work_output(stage: LabStage, owner: str, record_id: str) -> dict:
    row = db.get_conn().execute(
        f"SELECT o.*, w.source_file, {WORK_QUESTION} AS question, o.stage AS step "
        f"{WORK_JOIN} WHERE o.attempt_id=? AND {_work_where(stage)}",
        (record_id, owner, *WORK_STAGES[stage]),
    ).fetchone()
    record = db.row_to_dict(row, ("config", "summary", "payload", "inputs"))
    if record is None:
        raise KeyError("실행 기록을 찾을 수 없습니다.")
    return record


def _work_result(stage: LabStage, owner: str, record_id: str, pdf_page: int | None, offset: int, limit: int,
                 filename: str | None) -> dict:
    record = work_output(stage, owner, record_id)
    work_id, step = record.pop("work_id"), record.pop("step")
    source_file = record.pop("source_file")
    question = record.pop("question")
    inputs = record.pop("inputs") or {}
    result = workbench.result_page(record, step, inputs, offset, limit, preview=True, pdf_page=pdf_page, filename=filename)
    if "pdf" in result:
        source_file = result["pdf"]["filename"]
    parent = {"chunking": ("pdf", "parse"), "embed": ("chunking", "chunking"),
              "bm25": ("chunking", "chunking"), "dense": ("embedding", "embed")}.get(step)
    parents = []
    if parent and inputs.get(parent[1]):
        parents.append({"stage": parent[0], "kind": "work", "record_id": inputs[parent[1]]})
    return {"kind": "work", "step": step, "work_id": work_id, "source_file": source_file, "question": question,
            "settings": result["config"], "parents": parents, "result": result}


def saved_output(stage: LabStage, owner: str, record_id: str, *, version: bool = False) -> dict:
    row = db.get_conn().execute(
        f"SELECT * FROM lab_runs WHERE record_id=? AND stage=? AND owner=? "
        f"AND {DOCUMENT_VERSION}=? AND {VISIBLE_PREVIEW}",
        (record_id, stage, owner, version),
    ).fetchone()
    record = db.row_to_dict(row, ("inputs", "payload"))
    if record is None:
        raise KeyError("실행 기록을 찾을 수 없습니다.")
    record["payload"] = read_json(record["result_path"]) if record["result_path"] else record["payload"]
    return record


def read_run(stage: LabStage, owner: str, kind: HistoryKind, record_id: str,
             pdf_page: int | None, offset: int, limit: int, *, filename: str | None = None) -> dict:
    if kind == "work":
        return _work_result(stage, owner, record_id, pdf_page, offset, limit, filename)
    if kind == "preview":
        record = saved_output(stage, owner, record_id)
        inputs = record["inputs"]
        keys = {"pdf": ("parse",), "chunking": ("parse", "chunking"), "embedding": ("embed",)}.get(stage, ())
        settings = inputs.get("settings", {key: inputs[key] for key in keys if key in inputs})
        return {"kind": "preview", "inputs": inputs, "result": record["payload"],
                "settings": settings, "parents": inputs.get("parents", [])}
    elif kind == "archive" and stage == "pdf":
        found = db.get_conn().execute(f"SELECT path FROM artifacts WHERE path=? AND {ARCHIVED_PDF}", (record_id,)).fetchone()
        if found is not None:
            page = read_jsonl_row(found["path"], (pdf_page or 1) - 1)
            if page is not None:
                return {"kind": "archive", "source_file": page["source_file"], "result": {"page": page}}
    elif kind == "archive" and stage == "retrieval":
        found = db.get_conn().execute(f"SELECT result_path FROM runs AS r WHERE run_id=? AND {ARCHIVED_SEARCH}",
                                      (record_id,)).fetchone()
        if found is not None:
            return {"kind": "archive", "result": read_json(found["result_path"])}
    raise KeyError("실행 기록을 찾을 수 없습니다.")
