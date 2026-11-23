"""작업 큐(app/workers/queue.py)의 Worker.

큐는 두 갈래(lane)로 나눠 스레드 하나씩 처리한다.
  team   팀 작업(인덱스 빌드·실험)과 데이터 화면의 버전 생성·검색 (오래 걸린다)
  steps  단계별 작업의 단계 실행 (app/experiments/workbench/jobs.py)
UI/API 는 큐에 넣기만 하고 Worker 가 하나씩 꺼내 실행한다. 갈래마다 따로 돌려, 긴 인덱스 빌드가
단계 실행을 막지 않는다. 작업을 맡는 방법·취소·중단된 작업 처리는 queue.py 를 본다.

    python -m app.workers.worker
"""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from app.storage.models import Experiment, IndexVersionRecord

import logging
import time
from contextlib import contextmanager
from threading import Event, Thread
from typing import Any, Callable, Iterator

from app.config import PipelineConfig
from app.storage import db
from app.storage.status import ExperimentStatus, IndexStatus
from app.workers import queue
from app.workers.queue import (
    BUILD_INDEX,
    BUILD_SUBMISSION_INDEX,
    DATA_VERSION,
    RUN_EXPERIMENT,
    TEAM_KINDS,
    WORK_STEP,
    Progress,
)

logger = logging.getLogger(__name__)
LANES = {"team": {"exclude": (WORK_STEP,)}, "steps": {"kinds": (WORK_STEP,)}}


def enqueue(kind: str, payload: dict[str, Any], created_by: str = "unknown", *, key: str | None = None) -> str:
    """팀 작업을 큐에 넣는다. 반환: job_id."""
    return queue.enqueue(kind, payload, created_by, key=key)["job_id"]


def list_jobs(limit: int = 50) -> list[dict[str, Any]]:
    """최근 팀 작업."""
    return queue.list_team(limit)


def job_status(job_id: str) -> dict[str, Any]:
    return queue.get(job_id, kinds=TEAM_KINDS)


def queue_index_build(config: dict[str, Any], owner: str) -> str:
    cfg = PipelineConfig.model_validate(config)
    return enqueue(BUILD_INDEX, {"config_yaml": cfg.to_yaml()}, owner)


@contextmanager
def claim_next() -> Iterator[dict[str, Any] | None]:
    """team 갈래에서 대기 중인 작업 하나를 맡는다 (없으면 None). with 블록이 끝날 때까지 그 작업의 잠금을 쥔다."""
    with queue.claim(**LANES["team"]) as job:
        yield job


def _build_index(job: dict[str, Any], key: str | None, progress: Progress) -> dict:
    from app.pipeline.offline import build_index

    cfg = PipelineConfig.from_yaml_str(job["payload"]["config_yaml"])
    iv = build_index(cfg, job["owner"], progress=progress)
    return {"index_version": iv.index_version, "chunks": iv.chunk_count}


def _build_submission_index(job: dict[str, Any], key: str | None, progress: Progress) -> dict:
    from app.submission import selection

    cfg = PipelineConfig.from_yaml_str(job["payload"]["config_yaml"])
    iv = selection.build_official_index(cfg, job["owner"], progress=progress, openai_api_key=key)
    return {"index_version": iv.index_version, "chunks": iv.chunk_count}


def _run_experiment(job: dict[str, Any], key: str | None, progress: Progress) -> dict:
    from app.experiments.runner import run_experiment

    return run_experiment(job["payload"]["experiment_id"], progress=progress)


def _data_version(job: dict[str, Any], key: str | None, progress: Progress) -> None:
    from app.experiments import version_jobs

    version_jobs.execute(job, key, progress)


def _work_step(job: dict[str, Any], key: str | None, progress: Progress) -> None:
    from app.experiments.workbench import jobs

    jobs.execute(job, key, progress)


HANDLERS: dict[str, queue.Handler] = {
    BUILD_INDEX: _build_index, BUILD_SUBMISSION_INDEX: _build_submission_index, RUN_EXPERIMENT: _run_experiment,
    DATA_VERSION: _data_version, WORK_STEP: _work_step,
}


def _unknown(job: dict[str, Any], key: str | None, progress: Progress) -> None:
    raise ValueError(f"알 수 없는 작업 종류 {job['kind']}")


def run_claimed(job: dict[str, Any]) -> None:
    queue.run(job, HANDLERS.get(job["kind"], _unknown))


def _run_next(lane: str) -> bool:
    with queue.claim(**LANES[lane]) as job:
        if job is None:
            return False
        run_claimed(job)
        return True


def run_next_job() -> bool:
    """팀 작업 또는 데이터 버전 생성 하나를 실행한다. 실행한 것이 없으면 False."""
    return _run_next("team")


def run_next_step() -> bool:
    """단계 실행 하나를 실행한다 (대기 중이거나, 실행하던 프로세스가 사라진 것). 실행한 것이 없으면 False."""
    return _run_next("steps")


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


QUEUES: tuple[Callable[[], bool], ...] = (run_next_job, run_next_step)


def _serve(run_next: Callable[[], bool], stop: Event, poll_seconds: float) -> None:
    while not stop.is_set():
        try:
            if run_next():
                continue
        except SQLAlchemyError:
            logger.exception("작업 큐를 읽거나 갱신하지 못했습니다")
        stop.wait(poll_seconds)


def main(poll_seconds: float = 2.0, once: bool = False) -> None:
    """once=True: 두 갈래가 모두 빌 때까지 차례로 실행하고 끝낸다 (테스트·스크립트).
    아니면 갈래마다 스레드 하나로 계속 기다리며 실행한다."""
    logging.basicConfig(level=logging.INFO)
    recover_stale()
    logger.info("worker started")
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


if __name__ == "__main__":
    main()
