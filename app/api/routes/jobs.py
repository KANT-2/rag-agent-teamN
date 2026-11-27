"""팀 작업 큐 조회: 재현·제출 인덱스 작업의 상태와 멈춘 작업 확인."""
from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import Owner, http_errors
from app.workers import queue

router = APIRouter()


@router.get("/jobs")
def jobs(limit: int = 50, include_personal: bool = False, owner: Owner = "local") -> list[dict]:
    return queue.list_visible(owner, limit) if include_personal else queue.list_team(limit)


@router.get("/jobs/summary")
def job_summary(owner: Owner = "local") -> dict:
    return queue.visible_counts(owner)


@router.post("/jobs/{job_id}/acknowledge")
def acknowledge_job(job_id: str, owner: Owner) -> dict:
    with http_errors():
        return queue.acknowledge(job_id, owner)


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    with http_errors():
        return queue.get(job_id, kinds=queue.TEAM_KINDS)
