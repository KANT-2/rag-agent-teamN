"""SQLite 에 저장하는 상태 값. ORM 모델의 CHECK 제약이 같은 값만 받는다."""
from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    """작업 큐(jobs) 한 건의 상태. 데이터 버전 목록의 상태 필터도 이 값을 쓴다."""
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE = (JobStatus.QUEUED, JobStatus.RUNNING)  # 아직 끝나지 않은 작업


class ExperimentStatus(StrEnum):
    CREATED = "created"
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class IndexStatus(StrEnum):
    BUILDING = "building"
    READY = "ready"
    FAILED = "failed"


class RunStatus(StrEnum):
    """질문 실행(runs)과 단계 Trace(stage_traces)의 상태."""
    RUNNING = "running"
    OK = "ok"
    ERROR = "error"
    CANCELLED = "cancelled"
