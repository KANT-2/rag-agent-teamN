"""질의·Trace 기록의 ORM 저장·조회와 소유자별 공개 범위."""
from __future__ import annotations
from typing import Any, Literal
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.exc import NoResultFound
from app.schemas.models import utcnow
from app.storage import access, db
from app.storage.artifacts import read_json
from app.storage.models import Experiment, IndexVersionRecord, Run, StageTrace, WorkTrace, RagWork, WorkOutput

RunSource = Literal["all", "manual", "submission", "experiment"]
TraceSource = Literal["all", "manual", "submission", "work", "experiment", "index"]


def create_run(run_id: str, *, trace_id: str, question: str, created_by: str, config_hash: str,
               index_version: str, experiment_id: str | None = None, experiment_attempt: str | None = None,
               question_id: str | None = None) -> None:
    db.add(Run(run_id=run_id, experiment_id=experiment_id, experiment_attempt=experiment_attempt, trace_id=trace_id,
               question_id=question_id, question=question, created_at=utcnow().isoformat(), created_by=created_by,
               pipeline_config_hash=config_hash, index_version=index_version, status="running"))


def finish_run(run_id: str, *, status: str, total_ms: float, result_path: str, summary: dict[str, Any], error: str | None) -> None:
    db.execute(update(Run).where(Run.run_id == run_id).values(status=status, total_ms=total_ms,
                                                           result_path=result_path, summary=summary, error=error))


def list_runs(owner: str, *, limit: int, offset: int, experiment_id: str | None,
              source: RunSource, search: str, status: str) -> tuple[list[dict], int]:
    conditions = [access.trace_visible(Run.trace_id, owner)]
    if experiment_id:
        attempt = select(Experiment.active_attempt).where(Experiment.experiment_id == Run.experiment_id).scalar_subquery()
        conditions.extend((Run.experiment_id == experiment_id, Run.experiment_attempt.is_(attempt)))
    if source == "manual":
        conditions.extend((Run.experiment_id.is_(None), or_(Run.created_by.is_(None), ~Run.created_by.startswith("submission:"))))
    elif source == "submission":
        conditions.append(Run.created_by.startswith("submission:"))
    elif source == "experiment":
        conditions.append(Run.experiment_id.is_not(None))
    if search.strip():
        conditions.append(Run.question.like(f"%{search.strip()}%"))
    if status:
        conditions.append(Run.status == status)
    total = db.scalar(select(func.count()).select_from(Run).where(*conditions))
    rows = db.rows(select(Run).where(*conditions).order_by(Run.created_at.desc()).limit(limit).offset(offset))
    return rows, total


def get_run(run_id: str, owner: str) -> dict:
    record = db.row(select(Run).where(Run.run_id == run_id, access.trace_visible(Run.trace_id, owner)))
    if record is None:
        raise NoResultFound("실행 기록을 찾을 수 없습니다.")
    return {"run": record, "result": read_json(record["result_path"]) if record["result_path"] else None}


def list_traces(owner: str, *, limit: int, offset: int, search: str,
                source: TraceSource, errors_only: bool, trace_id: str | None = None, category: str = "all") -> tuple[list[dict], int]:
    stages = select(StageTrace.trace_id, func.min(StageTrace.start_time).label("started_at"),
        func.min(StageTrace.run_id).label("run_id"), func.min(StageTrace.stage_type).label("stage_type"),
        func.count().label("stages"), func.max(case((StageTrace.status == "error", 1), else_=0)).label("has_error"),
        func.max(case((StageTrace.parent_stage_id.is_(None), StageTrace.duration_ms))).label("total_ms"))\
        .group_by(StageTrace.trace_id).subquery()
    question = func.coalesce(Run.question, func.nullif(RagWork.question, ""), RagWork.name)
    # Materialize these small metadata sets once. A correlated EXISTS used to
    # rescan the (large JSON-bearing) work output table for every trace, twice.
    index_authors = select(IndexVersionRecord.trace_id, func.min(IndexVersionRecord.created_by).label('author')).group_by(IndexVersionRecord.trace_id).subquery()
    author = func.coalesce(Run.created_by, RagWork.owner, index_authors.c.author)
    query = select(stages, question.label("question"), author.label("created_by"),
                   Run.experiment_id, Run.status.label("run_status"), Run.index_version)\
        .outerjoin(Run, Run.run_id == stages.c.run_id)\
        .outerjoin(WorkTrace, WorkTrace.trace_id == stages.c.trace_id)\
        .outerjoin(RagWork, RagWork.work_id == WorkTrace.work_id)\
        .outerjoin(index_authors, index_authors.c.trace_id == stages.c.trace_id).where(access.trace_visible(stages.c.trace_id, owner))
    answered_work = stages.c.trace_id.in_(select(WorkOutput.trace_id).where(WorkOutput.stage == 'generation', WorkOutput.trace_id.is_not(None)))
    is_question = or_(Run.run_id.is_not(None), answered_work)
    if category == "questions":
        query = query.where(is_question)
    elif category == "work":
        query = query.where(~is_question)
    if trace_id:
        query = query.where(stages.c.trace_id == trace_id)
    if source == "manual":
        query = query.where(stages.c.stage_type == "online", Run.experiment_id.is_(None),
                            or_(Run.created_by.is_(None), ~Run.created_by.startswith("submission:")))
    elif source == "submission":
        query = query.where(Run.created_by.startswith("submission:"))
    elif source == "experiment":
        query = query.where(Run.experiment_id.is_not(None))
    elif source == "index":
        query = query.where(stages.c.stage_type == "offline")
    elif source == "work":
        query = query.where(WorkTrace.work_id.is_not(None))
    if search.strip():
        query = query.where(question.like(f"%{search.strip()}%"))
    if errors_only:
        query = query.where(or_(stages.c.has_error == 1, Run.status == "error"))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    return db.rows(query.order_by(stages.c.started_at.desc()).limit(limit).offset(offset)), total


def trace_is_visible(trace_id: str, owner: str) -> bool:
    return bool(db.scalar(select(access.trace_visible(trace_id, owner))))
