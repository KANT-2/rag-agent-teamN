"""모든 작업 종류의 ORM 큐: 선점·진행·취소·실패·중단 복구."""
from __future__ import annotations
import logging
import os
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from time import monotonic
from typing import Any
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session
from app.cancellation import JobCancelled, cancellation_scope, checkpoint
from app.observability.tracer import new_id
from app.schemas.models import utcnow
from app.storage import credentials, db
from app.storage.models import Job, JobAcknowledgement, LabRun
from app.storage.status import ACTIVE, JobStatus
from app.workers import execution

logger = logging.getLogger(__name__)
BUILD_INDEX = "build_index"
BUILD_SUBMISSION_INDEX = "build_submission_index"
RUN_EXPERIMENT = "run_experiment"
DATA_VERSION = "data_version"
WORK_STEP = "work_step"
REMOTE_IMPORT = "remote_import"
TEAM_KINDS = (BUILD_INDEX, BUILD_SUBMISSION_INDEX, RUN_EXPERIMENT, REMOTE_IMPORT)
RESUMABLE = frozenset({DATA_VERSION, WORK_STEP, REMOTE_IMPORT})
TEAM_VISIBLE_KINDS = (*TEAM_KINDS, DATA_VERSION, WORK_STEP)
MAX_RECOVERIES = 2
STATUS_FIELDS = ("job_id", "kind", "owner", "work_id", "stage", "status", "cancel_requested", "progress", "result",
                 "invalidated", "error", "created_at", "updated_at", "started_at", "finished_at", "retry_count", "execution")
Progress = Callable[..., None]
Handler = Callable[[dict[str, Any], str | None, Progress], Any]


def progress_value(message: str, completed: int | None = None, total: int | None = None) -> dict:
    return {"message": message, "completed": completed, "total": total}


def enqueue(kind: str, payload: dict[str, Any], owner: str, *, key: str | None = None, work_id: str | None = None,
            stage: str | None = None, progress: dict | None = None) -> dict[str, Any]:
    job_id, now = new_id("job"), utcnow().isoformat()
    db.add(Job(job_id=job_id, kind=kind, owner=owner, work_id=work_id, stage=stage, payload=payload,
               credential=credentials.seal(key), status=JobStatus.QUEUED,
               progress=progress or progress_value("실행 대기 중"), created_at=now, updated_at=now))
    return get(job_id)


def get(job_id: str, *, kinds: Iterable[str] | None = None, owner: str | None = None,
        work_id: str | None = None) -> dict[str, Any]:
    statement = select(*(getattr(Job, field) for field in STATUS_FIELDS)).where(Job.job_id == job_id)
    if kinds is not None:
        statement = statement.where(Job.kind.in_(tuple(kinds)))
    if owner is not None:
        statement = statement.where(Job.owner == owner)
    if work_id is not None:
        statement = statement.where(Job.work_id == work_id)
    record = db.row(statement)
    if record is None:
        raise NoResultFound("작업을 찾을 수 없습니다.")
    return record


def latest_for_work(work_id: str) -> dict[str, Any] | None:
    return db.row(select(*(getattr(Job, field) for field in STATUS_FIELDS)).where(Job.work_id == work_id)
                  .order_by(Job.created_at.desc()).limit(1))


def list_team(limit: int = 50) -> list[dict[str, Any]]:
    return db.rows(select(*(getattr(Job, field) for field in (*STATUS_FIELDS, "payload")))
                   .where(Job.kind.in_(TEAM_KINDS)).order_by(Job.created_at.desc()).limit(limit))


def list_visible(owner: str, limit: int = 200) -> list[dict[str, Any]]:
    """Team work and data statuses; retry inputs are returned only to their owner."""
    rows = db.rows(select(*(getattr(Job, field) for field in (*STATUS_FIELDS, "payload")))
                   .where(or_(Job.kind.in_(TEAM_VISIBLE_KINDS), Job.owner == owner))
                   .order_by(Job.created_at.desc()).limit(max(1, min(limit, 500))))
    acknowledged=set(row["job_id"] for row in db.rows(select(JobAcknowledgement.job_id).where(JobAcknowledgement.owner == owner)))
    return [{**{key: job[key] for key in STATUS_FIELDS}, "acknowledged": job["job_id"] in acknowledged,
             "retry": ({key: job["payload"].get(key) for key in ("question", "sources")}
                       if job["kind"] == WORK_STEP and job["owner"] == owner else None)}
            for job in rows]



def visible_counts(owner: str) -> dict[str, int]:
    visible = or_(Job.kind.in_(TEAM_VISIBLE_KINDS), Job.owner == owner)
    counts = {row["status"]: row["n"] for row in db.rows(select(Job.status, func.count().label("n"))
              .where(visible).group_by(Job.status))}
    from app.local_time import today_start
    today = today_start().isoformat()
    counts["today_done"] = db.scalar(select(func.count()).select_from(Job).where(
        visible, Job.status == JobStatus.DONE, Job.finished_at >= today))
    from datetime import timedelta
    acknowledged=select(JobAcknowledgement.job_id).where(JobAcknowledgement.owner == owner)
    counts['my_unacknowledged_failed']=db.scalar(select(func.count()).select_from(Job).where(
        Job.owner == owner, Job.status == JobStatus.FAILED,
        Job.updated_at >= (utcnow()-timedelta(days=7)).isoformat(), Job.job_id.not_in(acknowledged)))
    return counts


def acknowledge(job_id: str, owner: str) -> dict:
    from sqlalchemy.dialects.sqlite import insert
    job=get(job_id,owner=owner)
    if job['status'] != JobStatus.FAILED: raise ValueError('멈춘 작업만 확인할 수 있어요.')
    db.execute(insert(JobAcknowledgement).values(owner=owner,job_id=job_id,acknowledged_at=utcnow().isoformat()).on_conflict_do_nothing())
    return {'acknowledged':True}


def team_counts() -> dict[str, int]:
    return {row["status"]: row["n"] for row in db.rows(select(Job.status, func.count().label("n"))
             .where(Job.kind.in_(TEAM_KINDS)).group_by(Job.status))}


def credential(job_id: str) -> str | None:
    return credentials.unseal(db.scalar(select(Job.credential).where(Job.job_id == job_id)))


def _recover_locked(session: Session, record: dict, exit_info: dict | None = None) -> None:
    """Only called with the job's OS lock and BEGIN IMMEDIATE held; record is read under both."""
    if record['status'] != JobStatus.RUNNING:
        return
    now = utcnow().isoformat()
    info = {**(record['execution'] or {}), **(exit_info or {})}
    if record['cancel_requested']:
        status, error = JobStatus.CANCELLED, None
    elif record['kind'] == DATA_VERSION and session.scalar(select(LabRun.record_id).where(LabRun.record_id == record['job_id'])):
        status, error = JobStatus.DONE, None
    elif info.get('active_operation') == 'encoder':
        status, error = JobStatus.FAILED, '엔코더 실행 중 프로세스가 종료되었습니다. 엔코더와 작업을 자동 재시작하지 않습니다.'
    elif info.get('external_pending'):
        status, error = JobStatus.FAILED, '외부 API 호출 결과의 저장 여부를 확인할 수 없어 자동 재실행을 중단했습니다. 중복 과금 가능성을 확인하세요.'
    elif record['kind'] not in RESUMABLE:
        status, error = JobStatus.FAILED, '실행하던 프로세스가 중단되었습니다. 이 작업은 자동 재개하지 않습니다.'
    elif record['retry_count'] >= MAX_RECOVERIES:
        status, error = JobStatus.FAILED, f'워커 중단 복구 한도({MAX_RECOVERIES}회)를 초과했습니다.'
    else:
        status, error = JobStatus.QUEUED, None
    info['recovered_at'] = now
    info.setdefault('exit_signal', 'unknown')
    values = dict(status=status, error=error, execution=info, updated_at=now)
    if status == JobStatus.QUEUED:
        values['retry_count'] = record['retry_count'] + 1
    else:
        values.update(credential=None, finished_at=now)
    session.execute(update(Job).where(Job.job_id == record['job_id'], Job.status == JobStatus.RUNNING).values(**values))
    logger.warning('job_recovered job_id=%s stage=%s retry_count=%s signal=%s status=%s',
                   record['job_id'], info.get('last_stage') or record['stage'],
                   values.get('retry_count', record['retry_count']), info['exit_signal'], status)


def update_execution(job_id: str, values: dict, *, session: Session | None = None) -> None:
    def save(current):
        row = current.scalar(select(Job).where(Job.job_id == job_id, Job.status == JobStatus.RUNNING))
        if row is not None:
            row.execution = {**(row.execution or {}), **values}
            row.updated_at = utcnow().isoformat()
    if session is not None:
        save(session)
    else:
        with db.transaction() as current:
            save(current)


def _take(held: ExitStack, kinds: tuple[str, ...] | None, exclude: tuple[str, ...],
          job_id: str | None) -> dict[str, Any] | None:
    statement = select(Job.job_id).where(Job.status.in_(ACTIVE))
    if kinds is not None:
        statement = statement.where(Job.kind.in_(kinds))
    if exclude:
        statement = statement.where(Job.kind.not_in(exclude))
    if job_id is not None:
        statement = statement.where(Job.job_id == job_id)
    for candidate in db.rows(statement.order_by(Job.created_at, Job.job_id)):
        with ExitStack() as attempt:
            if not attempt.enter_context(db.operation_lock("jobs", candidate["job_id"])):
                continue
            with db.transaction() as session:
                row = session.scalar(select(Job).where(Job.job_id == candidate['job_id']))
                record = db.to_dict(row)
                if record is None:
                    continue
                if record['status'] == JobStatus.RUNNING:
                    _recover_locked(session, record)
                    session.flush()
                    session.refresh(row)
                if row.status != JobStatus.QUEUED:
                    continue
                if row.cancel_requested:
                    row.status, row.credential, row.finished_at = JobStatus.CANCELLED, None, utcnow().isoformat()
                    continue
                row.status = JobStatus.RUNNING
                row.started_at = row.started_at or utcnow().isoformat()
                row.updated_at = utcnow().isoformat()
                row.execution = {**(row.execution or {}), 'pid': os.getpid(), 'active_operation': None}
                session.flush()
                record = db.to_dict(row)
            if record is None:
                continue
            held.enter_context(attempt.pop_all())
            return record
    return None


@contextmanager
def claim(*, kinds: Iterable[str] | None = None, exclude: Iterable[str] = (),
          job_id: str | None = None) -> Iterator[dict[str, Any] | None]:
    with ExitStack() as held:
        yield _take(held, tuple(kinds) if kinds is not None else None, tuple(exclude), job_id)


def reporter(job_id: str) -> Progress:
    last = {"message": None, "at": 0.0}
    def report(message: str, completed: int | None = None, total: int | None = None) -> None:
        checkpoint()
        now = monotonic()
        if message != last["message"] or (total is not None and completed == total) or now - last["at"] >= 0.75:
            with db.transaction() as session:
                session.execute(update(Job).where(Job.job_id == job_id, Job.status == JobStatus.RUNNING).values(
                    progress=progress_value(message, completed, total), updated_at=utcnow().isoformat()))
                if message != last['message']:
                    update_execution(job_id, {'last_stage': message}, session=session)
            logger.info('job_progress job_id=%s stage=%s completed=%s total=%s', job_id, message, completed, total)
            last.update(message=message, at=now)
    return report


def finish(job_id: str, result: Any = None, *, invalidated: list[str] | None = None,
           progress: dict | None = None, session: Session | None = None) -> None:
    values = dict(status=JobStatus.DONE, result=result, credential=None, finished_at=utcnow().isoformat(), updated_at=utcnow().isoformat())
    if invalidated is not None:
        values["invalidated"] = invalidated
    if progress is not None:
        values["progress"] = progress
    statement = update(Job).where(Job.job_id == job_id, Job.status == JobStatus.RUNNING).values(**values)
    if session is not None:
        session.execute(statement)
    else:
        db.execute(statement)


def fail(job_id: str, exc: BaseException, key: str | None = None) -> None:
    message = str(exc).replace(key, "***") if key else str(exc)
    message = message or "실행에 실패했습니다."
    info = get(job_id).get('execution') or {}
    if info.get('active_operation') == 'encoder':
        message = f"엔코더 실패 ({info.get('last_operation', 'encoder')}): {message} · 자동 재시작하지 않습니다."
    db.execute(update(Job).where(Job.job_id == job_id, Job.status == JobStatus.RUNNING).values(
        status=case((Job.cancel_requested != 0, JobStatus.CANCELLED), else_=JobStatus.FAILED),
        error=case((Job.cancel_requested != 0, None), else_=message), credential=None,
        finished_at=utcnow().isoformat(), updated_at=utcnow().isoformat()))


def cancel(job_id: str, **scope: Any) -> dict[str, Any]:
    get(job_id, **scope)
    db.execute(update(Job).where(Job.job_id == job_id, Job.status.in_(ACTIVE)).values(
        cancel_requested=1, status=case((Job.status == JobStatus.QUEUED, JobStatus.CANCELLED), else_=Job.status),
        credential=None, finished_at=case((Job.status == JobStatus.QUEUED, utcnow().isoformat()), else_=Job.finished_at),
        updated_at=utcnow().isoformat()))
    # A live worker owns this lock. An orphan is finalized immediately, without waiting for a restart.
    recover_stale(job_id=job_id)
    return get(job_id, **scope)


def _check_cancelled(job_id: str) -> None:
    record = db.row(select(Job.cancel_requested).where(Job.job_id == job_id))
    if record is None or record["cancel_requested"]:
        raise JobCancelled("작업이 취소되었습니다.")


def run(job: dict[str, Any], handler: Handler | None) -> None:
    job_id, key = job["job_id"], None
    try:
        logger.info('job_started job_id=%s pid=%s stage=%s retry_count=%s', job_id, os.getpid(), job['stage'], job['retry_count'])
        with cancellation_scope(lambda: _check_cancelled(job_id)), execution.observe(lambda values: update_execution(job_id, values)):
            checkpoint()
            key = credentials.unseal(job["credential"])
            if handler is None:
                raise ValueError(f"알 수 없는 작업 종류 {job['kind']}")
            result = handler(job, key, reporter(job_id))
            checkpoint()
        finish(job_id, result)
    except JobCancelled as exc:
        fail(job_id, exc, key)
    except Exception as exc:
        logger.exception("작업 %s (%s) 실행에 실패했습니다", job_id, job["kind"])
        fail(job_id, exc, key)


def recover_stale(*, job_id: str | None = None, pid: int | None = None, exit_info: dict | None = None) -> None:
    statement = select(Job.job_id).where(Job.status == JobStatus.RUNNING)
    if job_id is not None:
        statement = statement.where(Job.job_id == job_id)
    for record in db.rows(statement):
        with db.operation_lock("jobs", record["job_id"]) as acquired:
            if not acquired:
                continue
            with db.transaction() as session:
                fresh = db.to_dict(session.scalar(select(Job).where(Job.job_id == record['job_id'])))
                if fresh and (pid is None or (fresh['execution'] or {}).get('pid') == pid):
                    _recover_locked(session, fresh, exit_info)
