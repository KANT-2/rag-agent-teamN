"""개인 작업에 딸린 기록은 소유자만 조회하는 ORM 조건."""
from sqlalchemy import exists, select
from sqlalchemy.orm import aliased
from app.storage.models import RagWork, WorkTrace


def work_visible(work_id, owner: str):
    work = aliased(RagWork)
    return ~exists(select(work.work_id).where(work.work_id == work_id, work.owner.is_not(owner)).correlate_except(work))


def trace_visible(trace_id, owner: str):
    trace, work = aliased(WorkTrace), aliased(RagWork)
    return ~exists(select(trace.trace_id).join(work, work.work_id == trace.work_id).where(
        trace.trace_id == trace_id, work.owner.is_not(owner)).correlate_except(trace, work))
