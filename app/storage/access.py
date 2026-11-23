"""개인 작업에 딸린 기록은 소유자만 조회하는 ORM 조건."""
from sqlalchemy import exists, select
from app.storage.models import RagWork, WorkTrace


def work_visible(work_id, owner: str):
    return ~exists(select(RagWork.work_id).where(RagWork.work_id == work_id, RagWork.owner.is_not(owner)))


def trace_visible(trace_id, owner: str):
    work_id = select(WorkTrace.work_id).where(WorkTrace.trace_id == trace_id).scalar_subquery()
    return work_visible(work_id, owner)
