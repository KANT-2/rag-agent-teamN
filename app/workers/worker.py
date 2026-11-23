"""SQLite 기반 작업 큐 Worker (단일 프로세스).

UI/API 는 jobs 테이블에 작업을 넣기만 하고(enqueue), 이 Worker 가 하나씩 꺼내 실행한다.
→ 인덱스 빌드/배치 실험 같은 긴 작업이 API 요청을 막지 않는다.

작업 선점: BEGIN IMMEDIATE 트랜잭션 안에서 queued → running 으로 바꾸므로 Worker 를 여러 개 띄워도
같은 작업을 두 번 실행하지 않는다.

    python -m app.workers.worker
"""
from __future__ import annotations

import logging
import sqlite3
import time
import traceback
from contextlib import ExitStack, contextmanager
from threading import Event, Thread
from typing import Any, Iterator

from app.config import PipelineConfig
from app.observability.tracer import new_id
from app.schemas.models import utcnow
from app.storage import db

logger = logging.getLogger(__name__)

def enqueue(kind: str, payload: dict[str, Any], created_by: str = "unknown") -> str:
    job_id = new_id("job")
    db.get_conn().execute("INSERT INTO jobs (job_id, kind, payload, created_at, created_by, status) VALUES (?,?,?,?,?,?)",
                          (job_id, kind, db.dumps(payload), utcnow().isoformat(), created_by, "queued"))
    if kind == "run_experiment":
        db.get_conn().execute("UPDATE experiments SET status='queued' WHERE experiment_id=? AND status='created'",
                              (payload["experiment_id"],))
    return job_id


def list_jobs(limit: int = 50) -> list[dict[str, Any]]:
    return db.query("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,), json_cols=("payload", "result"))


@contextmanager
def claim_next() -> Iterator[dict[str, Any] | None]:
    with ExitStack() as locks:
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if row is not None and locks.enter_context(db.operation_lock("jobs", row["job_id"])):
                conn.execute("UPDATE jobs SET status='running', started_at=? WHERE job_id=?",
                             (utcnow().isoformat(), row["job_id"]))
                job = db.row_to_dict(row, ("payload",))
            else:
                job = None
        yield job


def _progress(job_id: str):
    def f(msg: str) -> None:
        print(f"[{job_id}] {msg}", flush=True)
        db.get_conn().execute("UPDATE jobs SET progress=? WHERE job_id=?", (msg, job_id))
    return f


def execute(job: dict[str, Any]) -> Any:
    from app.experiments.runner import run_experiment
    from app.pipeline.offline import build_index

    p = job["payload"]
    prog = _progress(job["job_id"])
    if job["kind"] == "build_index":
        iv = build_index(PipelineConfig.from_yaml_str(p["config_yaml"]), job.get("created_by") or "worker", progress=prog)
        return {"index_version": iv.index_version, "chunks": iv.chunk_count}
    if job["kind"] == "run_experiment":
        return run_experiment(p["experiment_id"], progress=prog)
    raise ValueError(f"unknown job kind {job['kind']}")


def recover_stale() -> None:
    """실행 프로세스가 사라진 작업만 실패로 기록한다."""
    entities = (("jobs", "job_id", "running"), ("experiments", "experiment_id", "running"),
                ("index_versions", "index_version", "building"))
    for table, key, status in entities:
        for row in db.query(f"SELECT {key} FROM {table} WHERE status=?", (status,)):
            with db.operation_lock(table, row[key]) as acquired:
                if acquired:
                    conn = db.get_conn()
                    conn.execute(f"UPDATE {table} SET status='failed', error=? WHERE {key}=? AND status=?",
                                 (f"execution interrupted while {status}", row[key], status))


def run_next_step() -> bool:
    from app.experiments.workbench import run_job

    for row in db.query("SELECT job_id FROM rag_work_jobs WHERE status IN ('queued', 'running') ORDER BY created_at"):
        if run_job(row["job_id"]):
            return True
    return False


def _step_loop(stop: Event, poll_seconds: float) -> None:
    while not stop.is_set():
        try:
            if run_next_step():
                continue
        except sqlite3.Error:
            logger.exception("Could not read or update the step queue")
        stop.wait(poll_seconds)


def main(poll_seconds: float = 2.0, once: bool = False) -> None:
    recover_stale()
    print("worker started", flush=True)
    stop = Event()
    if not once:
        Thread(target=_step_loop, args=(stop, poll_seconds), daemon=True).start()
    try:
        while True:
            step_ran = run_next_step() if once else False
            with claim_next() as job:
                if job is not None:
                    _run_job(job)
            if job is None and not step_ran:
                if once:
                    return
                time.sleep(poll_seconds)
    finally:
        stop.set()


def _run_job(job: dict[str, Any]) -> None:
    try:
        result = execute(job)
        db.get_conn().execute("UPDATE jobs SET status='done', finished_at=?, result=? WHERE job_id=?",
                              (utcnow().isoformat(), db.dumps(result), job["job_id"]))
    except Exception as e:  # 실패 작업도 보존
        db.get_conn().execute("UPDATE jobs SET status='failed', finished_at=?, error=? WHERE job_id=?",
                              (utcnow().isoformat(), f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=8)}",
                               job["job_id"]))


if __name__ == "__main__":
    main()
