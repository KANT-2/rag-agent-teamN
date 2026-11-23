"""단계 실행을 작업 큐(kind=work_step)에 맡기고 취소한다. 작업 하나에는 실행 중인 단계가 하나뿐이다."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.storage.models import RagWork

from typing import Any

from sqlalchemy.exc import NoResultFound
from app.errors import Conflict
from app.experiments.workbench.records import get_record
from app.experiments.workbench.steps import StepRequest, check_step, run
from app.pipeline import stages
from app.storage import db
from app.workers import queue
from app.workers.queue import WORK_STEP, Progress


def start_job(work_id: str, owner: str, stage: str, req: StepRequest, key: str | None = None) -> dict:
    check_step(get_record(work_id, owner), stage, req)
    with db.transaction():
        check_step(get_record(work_id, owner), stage, req)
        try:
            job = queue.enqueue(WORK_STEP, req.model_dump(mode="json"), owner, key=key, work_id=work_id, stage=stage)
        except IntegrityError as exc:  # 같은 작업에 실행 중인 단계가 이미 있다 (ix_jobs_work_active)
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.") from exc
    return {name: job[name] for name in ("job_id", "stage", "status", "progress")}


def cancel_job(work_id: str, owner: str, job_id: str) -> dict:
    get_record(work_id, owner)
    return queue.cancel(job_id, kinds=(WORK_STEP,), work_id=work_id)


def execute(job: dict[str, Any], key: str | None, progress: Progress) -> None:
    """작업 큐 Worker 가 부른다. 성공하면 run() 이 결과와 같은 트랜잭션에서 작업을 done 으로 바꾼다."""
    row = db.row(select(RagWork.owner).where(RagWork.work_id == job["work_id"]))
    if row is None:
        raise NoResultFound("작업을 찾을 수 없습니다.")
    stage = job["stage"]
    progress(f"{stages.BY_KEY[stage].label} 실행 중")
    run(job["work_id"], row["owner"], stage, StepRequest.model_validate(job["payload"]), key, progress,
        job_id=job["job_id"])


def run_job(job_id: str) -> bool:
    """대기 중인 단계 실행 하나를 맡아 실행한다. 다른 프로세스가 맡았거나 끝난 작업이면 False."""
    from app.workers.worker import HANDLERS

    with queue.claim(kinds=(WORK_STEP,), job_id=job_id) as job:
        if job is None:
            return False
        queue.run(job, HANDLERS.get(job["kind"]))
        return True
