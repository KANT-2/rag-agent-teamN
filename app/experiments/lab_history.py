"""Saved executions displayed by the four document analysis tools."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from app.experiments import workbench
from app.observability.tracer import new_id
from app.schemas.models import utcnow
from app.storage import db
from app.storage.artifacts import read_json, read_jsonl_row

LabStage = Literal["pdf", "chunking", "embedding", "retrieval"]
HistoryKind = Literal["preview", "work", "archive"]
WORK_STAGES = {"pdf": ("parse",), "chunking": ("chunking",), "embedding": ("embed",),
               "retrieval": ("dense", "bm25", "fusion", "rerank")}
JSON_DICT = TypeAdapter(dict)
WORK_JOIN = """
    FROM rag_work_outputs AS o
    JOIN rag_work AS w ON w.work_id=o.work_id
"""
WORK_STAGE = "o.stage"
ARCHIVED_SEARCH = """
    r.experiment_id IS NULL AND r.status='ok' AND r.result_path IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM work_traces p WHERE p.trace_id=r.trace_id)
    AND json_extract(r.summary, '$.validation') IS NULL
    AND NOT EXISTS (SELECT 1 FROM lab_runs AS l WHERE l.result_path=r.result_path)
"""
ARCHIVED_PDF = "category='parsed' AND work_id IS NULL AND instr(path, '__step_')=0"
VISIBLE_PREVIEW = """
    NOT EXISTS (
        SELECT 1 FROM artifacts a JOIN rag_work w ON w.work_id=a.work_id
        WHERE a.path=lab_runs.result_path AND w.owner<>lab_runs.owner
    )
"""


def save(stage: LabStage, owner: str, label: str, inputs: dict, result: dict | None = None,
         result_path: str | None = None) -> str:
    record_id = new_id("lab")
    payload = db.dumps(JSON_DICT.dump_python(result, mode="json")) if result is not None else None
    db.get_conn().execute(
        "INSERT INTO lab_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (record_id, stage, owner, label[:240], utcnow().isoformat(), db.dumps(inputs), payload, result_path),
    )
    return record_id


def _work_where(stage: LabStage) -> str:
    return f"w.owner=? AND {WORK_STAGE} IN ({','.join('?' for _ in WORK_STAGES[stage])})"


def list_runs(stage: LabStage, owner: str, offset: int, limit: int) -> dict:
    query = [
        f"SELECT 'preview' AS kind, record_id, label, created_at, stage AS step FROM lab_runs "
        f"WHERE owner=? AND stage=? AND {VISIBLE_PREVIEW}",
        f"SELECT 'work', o.attempt_id, w.name || ' · ' || w.source_file, o.completed_at, {WORK_STAGE}"
        f" {WORK_JOIN} WHERE {_work_where(stage)}",
    ]
    if stage == "pdf":
        query.append(f"SELECT 'archive', path, path, updated_at, 'parse' FROM artifacts WHERE {ARCHIVED_PDF}")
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


def _previous_attempts(work: dict, time: str) -> dict:
    # Before input references were saved, the last successful attempt at the
    # start of the run (or the frozen A result) supplied each dependency.
    attempts = (work["comparison"] or {}).get("outputs", {}).copy()
    earlier = db.query(f"SELECT o.attempt_id, {WORK_STAGE} AS step {WORK_JOIN} "
                       "WHERE w.work_id=? AND o.completed_at<=? ORDER BY o.completed_at", (work["work_id"], time))
    attempts.update({entry["step"]: entry["attempt_id"] for entry in earlier})
    return attempts


def _work_result(stage: LabStage, owner: str, record_id: str, pdf_page: int | None, offset: int, limit: int) -> dict:
    row = db.get_conn().execute(
        f"SELECT o.*, w.source_file, {WORK_STAGE} AS step "
        f"{WORK_JOIN} WHERE o.attempt_id=? AND {_work_where(stage)}",
        (record_id, owner, *WORK_STAGES[stage]),
    ).fetchone()
    record = db.row_to_dict(row, ("config", "summary", "payload", "inputs"))
    if record is None:
        raise KeyError("실행 기록을 찾을 수 없습니다.")
    work_id, step = record.pop("work_id"), record.pop("step")
    source_file, start_time = record.pop("source_file"), record["started_at"]
    inputs = record.pop("inputs")
    if inputs is None:
        inputs = _previous_attempts(workbench._work(work_id, owner), start_time)
    if step == "chunking" and pdf_page is None:
        pdf_page = min((page for chunk in record["payload"]["rows"] for page in chunk["pdf_pages"]), default=1)
    result = workbench._result_page(record, step, inputs, offset, limit, True, pdf_page)
    return {"kind": "work", "step": step, "work_id": work_id, "source_file": source_file, "result": result}


def read_run(stage: LabStage, owner: str, kind: HistoryKind, record_id: str,
             pdf_page: int | None, offset: int, limit: int) -> dict:
    if kind == "work":
        return _work_result(stage, owner, record_id, pdf_page, offset, limit)
    if kind == "preview":
        row = db.get_conn().execute(
            f"SELECT * FROM lab_runs WHERE record_id=? AND stage=? AND owner=? AND {VISIBLE_PREVIEW}",
            (record_id, stage, owner),
        ).fetchone()
        record = db.row_to_dict(row, ("inputs", "payload"))
        if record is not None:
            payload = read_json(record["result_path"]) if record["result_path"] else record["payload"]
            return {"kind": "preview", "inputs": record["inputs"], "result": payload}
    elif stage == "pdf":
        found = db.get_conn().execute(f"SELECT path FROM artifacts WHERE path=? AND {ARCHIVED_PDF}", (record_id,)).fetchone()
        if found is not None:
            page = read_jsonl_row(found["path"], (pdf_page or 1) - 1)
            if page is not None:
                return {"kind": "archive", "source_file": page["source_file"], "result": {"page": page}}
    elif stage == "retrieval":
        found = db.get_conn().execute(f"SELECT result_path FROM runs AS r WHERE run_id=? AND {ARCHIVED_SEARCH}",
                                      (record_id,)).fetchone()
        if found is not None:
            return {"kind": "archive", "result": read_json(found["result_path"])}
    raise KeyError("실행 기록을 찾을 수 없습니다.")
