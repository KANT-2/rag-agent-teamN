"""Trace 단계와 개인 작업 연결의 ORM 저장·조회."""
from typing import Any
from sqlalchemy import select, update
from app.storage import db
from app.storage.models import StageTrace, WorkTrace


def link_work(trace_id: str, work_id: str) -> None:
    db.add(WorkTrace(trace_id=trace_id, work_id=work_id))


def start_stage(*, stage_id: str, trace_id: str, run_id: str | None, parent_stage_id: str | None, name: str,
                stage_type: str, seq: int, input_reference: Any, config: Any, start_time: str) -> None:
    db.add(StageTrace(stage_id=stage_id, trace_id=trace_id, run_id=run_id, parent_stage_id=parent_stage_id,
                      stage_name=name, stage_type=stage_type, seq=seq, input_reference=input_reference,
                      config_snapshot=config, start_time=start_time, status="running"))


def finish_stage(stage_id: str, *, output_reference: Any, end_time: str, duration_ms: float, status: str,
                 error: str | None, artifacts: list[str], cache_hit: bool | None, cache_key: str | None,
                 cache_saved_ms: float | None, cache_saved_cost: float | None, depends_on: list[str],
                 operator: str | None) -> None:
    db.execute(update(StageTrace).where(StageTrace.stage_id == stage_id).values(
        output_reference=output_reference, end_time=end_time, duration_ms=duration_ms, status=status,
        error_message=error, artifacts=artifacts, cache_hit=None if cache_hit is None else int(cache_hit),
        cache_key=cache_key, cache_saved_ms=cache_saved_ms, cache_saved_cost=cache_saved_cost,
        depends_on=depends_on, operator=operator))


def load_stages(trace_id: str) -> list[dict[str, Any]]:
    return db.rows(select(StageTrace).where(StageTrace.trace_id == trace_id).order_by(StageTrace.seq))
