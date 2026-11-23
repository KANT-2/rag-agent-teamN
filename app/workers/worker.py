"""SQLite 기반 작업 큐 Worker.

큐는 두 스레드에서 처리한다.
  jobs, data_version_jobs  팀 작업과 문서 데이터 버전 생성 (오래 걸린다)
  rag_work_jobs  단계별 작업의 단계 실행 (app/experiments/workbench.run_job)
UI/API 는 큐에 넣기만 하고 Worker 가 하나씩 꺼내 실행한다. 큐마다 따로 돌려, 긴 인덱스 빌드가
단계 실행을 막지 않는다.

작업 선점: BEGIN IMMEDIATE 트랜잭션 안에서 queued → running 으로 바꾸므로 Worker 를 여러 개 띄워도
같은 작업을 두 번 실행하지 않는다. 실행하는 동안 작업마다 파일 잠금을 쥐어, 다른 프로세스가 '실행 중인지'를 안다.

    python -m app.workers.worker
"""
from __future__ import annotations

import logging
import sqlite3
import time
import traceback
from contextlib import ExitStack, contextmanager
from threading import Event, Thread
from typing import Any, Callable, Iterator, Literal

from app.config import PipelineConfig
from app.observability.tracer import new_id
from app.schemas.models import utcnow
from app.storage import db

logger = logging.getLogger(__name__)
JobKind = Literal["build_index", "build_submission_index", "run_experiment"]


def enqueue(kind: JobKind, payload: dict[str, Any], created_by: str = "unknown") -> str:
    job_id = new_id("job")
    db.get_conn().execute("INSERT INTO jobs (job_id, kind, payload, created_at, created_by, status) VALUES (?,?,?,?,?,?)",
                          (job_id, kind, db.dumps(payload), utcnow().isoformat(), created_by, "queued"))
    return job_id


def list_jobs(limit: int = 50) -> list[dict[str, Any]]:
    """최근 팀 작업. progress 는 마지막 진행 메시지(문자열)."""
    return db.query("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,), json_cols=("payload", "result"))


def job_status(job_id: str) -> dict[str, Any]:
    rows = db.query("SELECT job_id, status, progress, result, error FROM jobs WHERE job_id=?",
                    (job_id,), json_cols=("result",))
    if not rows:
        raise KeyError("작업을 찾을 수 없습니다.")
    return rows[0]


def queue_index_build(config: dict[str, Any], owner: str) -> str:
    cfg = PipelineConfig.model_validate(config)
    return enqueue("build_index", {"config_yaml": cfg.to_yaml()}, owner)


@contextmanager
def claim_next() -> Iterator[dict[str, Any] | None]:
    """대기 중인 팀 작업 하나를 맡는다 (없으면 None). with 블록이 끝날 때까지 그 작업의 잠금을 쥔다.
    고르기·잠그기·running 표시는 한 트랜잭션 안에서 한다 → 다른 Worker 는 그동안 기다렸다가 다음 작업을 고른다."""
    with ExitStack() as held:
        job = None
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if row is not None and held.enter_context(db.operation_lock("jobs", row["job_id"])):
                conn.execute("UPDATE jobs SET status='running', started_at=? WHERE job_id=?",
                             (utcnow().isoformat(), row["job_id"]))
                job = db.row_to_dict(row, ("payload",))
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
    if job["kind"] == "build_submission_index":
        from app.submission import selection

        iv = selection.build_official_index(PipelineConfig.from_yaml_str(p["config_yaml"]),
                                            job.get("created_by") or "worker", progress=prog,
                                            openai_api_key=selection.index_job_key(job["job_id"]))
        return {"index_version": iv.index_version, "chunks": iv.chunk_count}
    if job["kind"] == "run_experiment":
        return run_experiment(p["experiment_id"], progress=prog)
    raise ValueError(f"알 수 없는 작업 종류 {job['kind']}")


def recover_stale() -> None:
    """실행 프로세스가 사라진 팀 작업·실험·인덱스 빌드를 실패로 기록한다 (잠금이 풀려 있는 것만).
    단계 실행(rag_work_jobs)은 여기서 실패로 만들지 않는다: run_next_step 이 중단된 단계를 다시 맡아 이어서 실행한다."""
    entities = (("jobs", "job_id", "running"), ("experiments", "experiment_id", "running"),
                ("index_versions", "index_version", "building"))
    for table, key, status in entities:
        for row in db.query(f"SELECT {key} FROM {table} WHERE status=?", (status,)):
            with db.operation_lock(table, row[key]) as acquired:
                if acquired:
                    conn = db.get_conn()
                    conn.execute(f"UPDATE {table} SET status='failed', error=? WHERE {key}=? AND status=?",
                                 (f"execution interrupted while {status}", row[key], status))


def run_next_job() -> bool:
    """팀 작업 또는 데이터 버전 생성 하나를 실행한다."""
    with claim_next() as job:
        if job is not None:
            _run_job(job)
            return True

    from app.experiments.version_jobs import run_next

    return run_next()


def run_next_step() -> bool:
    """단계 실행 하나를 실행한다 (대기 중이거나, 실행하던 프로세스가 사라진 것). 실행한 것이 없으면 False."""
    from app.experiments.workbench import run_job

    for row in db.query("SELECT job_id FROM rag_work_jobs WHERE status IN ('queued', 'running') ORDER BY created_at"):
        if run_job(row["job_id"]):
            return True
    return False


QUEUES: tuple[Callable[[], bool], ...] = (run_next_job, run_next_step)


def _serve(run_next: Callable[[], bool], stop: Event, poll_seconds: float) -> None:
    while not stop.is_set():
        try:
            if run_next():
                continue
        except sqlite3.Error:
            logger.exception("작업 큐를 읽거나 갱신하지 못했습니다")
        stop.wait(poll_seconds)


def main(poll_seconds: float = 2.0, once: bool = False) -> None:
    """once=True: 두 큐가 모두 빌 때까지 차례로 실행하고 끝낸다 (테스트·스크립트).
    아니면 큐마다 스레드 하나로 계속 기다리며 실행한다."""
    recover_stale()
    print("worker started", flush=True)
    if once:
        while any([run_next() for run_next in QUEUES]):
            pass
        return
    stop = Event()
    threads = [Thread(target=_serve, args=(run_next, stop, poll_seconds), daemon=True) for run_next in QUEUES]
    for thread in threads:
        thread.start()
    try:
        while any(thread.is_alive() for thread in threads):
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
