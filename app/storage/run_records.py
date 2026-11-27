"""질의·Trace 기록의 ORM 저장."""
from __future__ import annotations
from typing import Any
from sqlalchemy import update
from app.schemas.models import utcnow
from app.storage import db
from app.storage.models import Run


def create_run(run_id: str, *, trace_id: str, question: str, created_by: str, config_hash: str,
               index_version: str, experiment_id: str | None = None, experiment_attempt: str | None = None,
               question_id: str | None = None) -> None:
    db.add(Run(run_id=run_id, experiment_id=experiment_id, experiment_attempt=experiment_attempt, trace_id=trace_id,
               question_id=question_id, question=question, created_at=utcnow().isoformat(), created_by=created_by,
               pipeline_config_hash=config_hash, index_version=index_version, status="running"))


def finish_run(run_id: str, *, status: str, total_ms: float, result_path: str, summary: dict[str, Any], error: str | None) -> None:
    db.execute(update(Run).where(Run.run_id == run_id).values(status=status, total_ms=total_ms,
                                                           result_path=result_path, summary=summary, error=error))
