"""작업 큐(app/workers/queue.py)의 Worker.

UI/API 는 큐에 넣기만 하고 Worker 가 하나씩 꺼내 실행한다 (기록 재현, 제출 인덱스 준비).
작업을 맡는 방법·취소·중단된 작업 처리는 queue.py 를 본다. 따로 도는 스레드가 팀 저장소의 기록을 주기적으로 읽는다.

    python -m app.workers.worker
"""
from __future__ import annotations

from sqlalchemy import select, update
from app.storage.models import Experiment, IndexVersionRecord

import logging
import os
import time
from threading import Event, Thread
from typing import Any

from app.config import PipelineConfig
from app.storage import db
from app.storage.status import ExperimentStatus, IndexStatus
from app.workers import queue
from app.workers.queue import BUILD_SUBMISSION_INDEX, REPRODUCE_RECORD, RUN_EXPERIMENT, Progress

logger = logging.getLogger(__name__)
LANES = {"team": {}}


def _build_submission_index(job: dict[str, Any], key: str | None, progress: Progress) -> dict:
    from app.submission import selection

    if job["payload"].get("record_id"):
        result = selection.install_record_index(job["payload"]["record_id"], job["owner"], progress=progress,
                                                openai_api_key=key)
        return result if isinstance(result, dict) else {"index_version": result.index_version, "chunks": result.chunk_count}
    cfg = PipelineConfig.from_yaml_str(job["payload"]["config_yaml"])
    iv = selection.build_official_index(cfg, job["owner"], progress=progress, openai_api_key=key)
    return {"index_version": iv.index_version, "chunks": iv.chunk_count}


def _run_experiment(job: dict[str, Any], key: str | None, progress: Progress) -> dict:
    from app.experiments.runner import run_experiment

    return run_experiment(job["payload"]["experiment_id"], progress=progress, openai_api_key=key)


def _reproduce_record(job, key, progress):
    from app.records.reproduce import execute
    return execute(job, key, progress)


def _run_record(job, key, progress):
    from app.records.execution import execute
    return execute(job, key, progress)


# RUN_EXPERIMENT: 예전 웹 화면이 큐에 넣어 둔 실험이 남아 있을 수 있어 처리기를 둔다 (새로 넣는 곳은 없다).
HANDLERS: dict[str, queue.Handler] = {
    BUILD_SUBMISSION_INDEX: _build_submission_index, RUN_EXPERIMENT: _run_experiment, REPRODUCE_RECORD: _reproduce_record,
    queue.RUN_RECORD: _run_record,
}


def run_next(lane: str = "team") -> bool:
    """지정한 갈래에서 작업 하나를 실행한다. 실행한 것이 없으면 False."""
    with queue.claim(**LANES[lane]) as job:
        if job is None:
            return False
        queue.run(job, HANDLERS.get(job["kind"]))
        return True


def recover_stale() -> None:
    queue.recover_stale()
    for model, field, status in ((Experiment, Experiment.experiment_id, ExperimentStatus.RUNNING),
                                 (IndexVersionRecord, IndexVersionRecord.index_version, IndexStatus.BUILDING)):
        for record in db.rows(select(field).where(model.status == status)):
            key = record[field.key]
            with db.operation_lock(model.__tablename__, key) as acquired:
                if acquired:
                    db.execute(update(model).where(field == key, model.status == status).values(
                        status="failed", error=f"execution interrupted while {status}"))


def _serve(lane: str, stop: Event, poll_seconds: float) -> None:
    while not stop.is_set():
        try:
            if run_next(lane):
                continue
        except Exception:
            logger.exception("작업 큐를 처리하지 못했습니다 lane=%s", lane)
        stop.wait(poll_seconds)


def _sync_records(stop: Event, interval: float) -> None:
    """Index records pushed to the team repository without `lab push` (plain git push, merges)."""
    from app.errors import Conflict
    from app.records import store
    while not stop.wait(interval):
        try:
            store.sync("worker")
        except Conflict as exc:  # another sync is running, or the remote is not configured/reachable
            logger.info("records sync skipped: %s", exc)
        except Exception:
            logger.exception("기록 저장소를 동기화하지 못했습니다")


def main(poll_seconds: float = 2.0, once: bool = False) -> None:
    """once=True: 큐가 빌 때까지 차례로 실행하고 끝낸다 (테스트·스크립트).
    아니면 갈래마다 스레드 하나로 계속 기다리며 실행한다."""
    logging.basicConfig(level=logging.INFO)
    recover_stale()
    logger.info("worker started")
    if once:
        while any([run_next(lane) for lane in LANES]):
            pass
        return
    stop = Event()
    threads = [Thread(target=_serve, args=(lane, stop, poll_seconds), daemon=True) for lane in LANES]
    for thread in threads:
        thread.start()
    sync_seconds = float(os.getenv("RAG_RECORD_SYNC_SECONDS", "300"))
    if sync_seconds > 0:
        Thread(target=_sync_records, args=(stop, sync_seconds), daemon=True).start()
    try:
        while all(thread.is_alive() for thread in threads):
            time.sleep(poll_seconds)
        raise RuntimeError('worker lane exited unexpectedly')
    finally:
        stop.set()


if __name__ == "__main__":
    import sys
    if '--child' in sys.argv:
        main()
    else:
        from app.workers.supervisor import supervise
        supervise()
