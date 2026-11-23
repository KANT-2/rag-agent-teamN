"""실행·트레이스 조회와 개인 작업의 공개 범위."""
from __future__ import annotations

from typing import Literal

from app.storage import access, db
from app.storage.artifacts import read_json

RunSource = Literal["all", "manual", "experiment"]
TraceSource = Literal["all", "manual", "experiment", "index"]
_RUN_VISIBLE = access.trace_visible("runs.trace_id")


def list_runs(owner: str, *, limit: int, offset: int, experiment_id: str | None,
              source: RunSource, search: str, status: str) -> tuple[list[dict], int]:
    where, params = [_RUN_VISIBLE], [owner]
    if experiment_id:
        where.append("experiment_id=? AND experiment_attempt IS "
                     "(SELECT active_attempt FROM experiments e WHERE e.experiment_id=runs.experiment_id)")
        params.append(experiment_id)
    if source == "manual":
        where.append("experiment_id IS NULL")
    elif source == "experiment":
        where.append("experiment_id IS NOT NULL")
    if search.strip():
        where.append("question LIKE ?")
        params.append(f"%{search.strip()}%")
    if status:
        where.append("status=?")
        params.append(status)
    clause = " WHERE " + " AND ".join(where)
    total = db.get_conn().execute(f"SELECT COUNT(*) FROM runs{clause}", tuple(params)).fetchone()[0]
    rows = db.query(f"SELECT * FROM runs{clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (*params, limit, offset), json_cols=("summary",))
    return rows, total


def get_run(run_id: str, owner: str) -> dict:
    rows = db.query(f"SELECT * FROM runs WHERE run_id=? AND {_RUN_VISIBLE}", (run_id, owner))
    if not rows:
        raise KeyError("실행 기록을 찾을 수 없습니다.")
    run = rows[0]
    result = read_json(run["result_path"]) if run["result_path"] else None
    return {"run": run, "result": result}


# Trace 한 건 = 그 trace_id 의 단계들. 질의 실행이면 runs 와 이어진다.
_TRACE_ROWS = (
    "WITH t AS (SELECT trace_id, MIN(start_time) AS started_at, MIN(run_id) AS run_id, "
    "MIN(stage_type) AS stage_type, COUNT(*) AS stages, MAX(status = 'error') AS has_error, "
    "MAX(CASE WHEN parent_stage_id IS NULL THEN duration_ms END) AS total_ms "
    "FROM stage_traces GROUP BY trace_id) "
    "SELECT t.*, r.question, r.experiment_id, r.status AS run_status, r.index_version"
    " FROM t LEFT JOIN runs r ON r.run_id = t.run_id"
)


def list_traces(owner: str, *, limit: int, offset: int, search: str,
                source: TraceSource, errors_only: bool) -> tuple[list[dict], int]:
    where, params = [access.trace_visible("t.trace_id")], [owner]
    if source == "manual":
        where.append("t.stage_type = 'online' AND r.experiment_id IS NULL")
    elif source == "experiment":
        where.append("r.experiment_id IS NOT NULL")
    elif source == "index":
        where.append("t.stage_type = 'offline'")
    if search.strip():
        where.append("r.question LIKE ?")
        params.append(f"%{search.strip()}%")
    if errors_only:
        where.append("(t.has_error = 1 OR r.status = 'error')")
    clause = " WHERE " + " AND ".join(where)
    total = db.get_conn().execute(f"SELECT COUNT(*) FROM ({_TRACE_ROWS}{clause})", tuple(params)).fetchone()[0]
    rows = db.query(f"{_TRACE_ROWS}{clause} ORDER BY t.started_at DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    return rows, total


def trace_is_visible(trace_id: str, owner: str) -> bool:
    row = db.get_conn().execute(f"SELECT {access.trace_visible('?')}", (trace_id, owner)).fetchone()
    return bool(row[0])
