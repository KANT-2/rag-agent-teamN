"""저장된 청킹·임베딩 버전으로 실행한 검색 기록."""
from datetime import datetime

from fastapi import APIRouter, Query

from app.api.deps import OpenAIKey, Owner, http_errors
from app.experiments import data_versions, lab_history, search_catalog, version_jobs
from app.storage.status import JobStatus

router = APIRouter(prefix="/data/versions/search")


@router.get("")
def list_searches(owner: Owner, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                  search: str = Query("", max_length=240), grouped: bool = False, method: str | None = None,
                  status: JobStatus | None = None, source_stage: str | None = None,
                  created_after: datetime | None = None, created_before: datetime | None = None) -> dict:
    with http_errors():
        return search_catalog.list_searches(
            owner, offset=offset, limit=limit, search=search, grouped=grouped, method=method, status=status,
            source_stage=source_stage, created_after=created_after, created_before=created_before,
        )


@router.post("/jobs", status_code=202)
def start_search(req: data_versions.VersionSearch, owner: Owner, key: OpenAIKey) -> dict:
    with http_errors():
        return version_jobs.enqueue_search(req, owner, key)


@router.post("/matches")
def matching_search(req: data_versions.VersionSearch, owner: Owner) -> dict:
    with http_errors():
        return search_catalog.same_search(req, owner)


@router.get("/result")
def search_result(kind: lab_history.HistoryKind, record_id: str, owner: Owner) -> dict:
    with http_errors():
        return search_catalog.result(owner, data_versions.VersionRef(kind=kind, record_id=record_id))
