"""실행(run)·Trace 목록과 상세."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import Owner, http_errors
from app.observability.tracer import load_trace_for_owner
from app.storage import run_records

router = APIRouter()


@router.get("/runs")
def runs(response: Response, owner: Owner, limit: Annotated[int, Query(ge=1, le=500)] = 50,
         offset: Annotated[int, Query(ge=0)] = 0, experiment_id: str | None = None,
         source: run_records.RunSource = "all", search: str = "", status: str = "") -> list[dict]:
    """실행 목록. source: all | manual(직접 실행) | submission(공식 제출) | experiment(실험 배치). 전체 건수는 X-Total-Count 헤더.
    experiment_id 를 주면 그 실험의 지금 결과(마지막 실행 시도)만."""
    rows, total = run_records.list_runs(
        owner, limit=limit, offset=offset, experiment_id=experiment_id, source=source, search=search, status=status,
    )
    response.headers["X-Total-Count"] = str(total)
    return rows


@router.get("/runs/{run_id}")
def run_detail(run_id: str, owner: Owner) -> dict:
    with http_errors():
        return run_records.get_run(run_id, owner)


@router.get("/traces")
def traces(response: Response, owner: Owner, limit: Annotated[int, Query(ge=1, le=200)] = 100,
           offset: Annotated[int, Query(ge=0)] = 0, search: str = "",
           source: run_records.TraceSource = "all", errors_only: bool = False,
           trace_id: Annotated[str | None, Query(max_length=120)] = None) -> list[dict]:
    """Trace 목록(최근 순). 질문·오류 여부·전체 시간을 함께 준다. 전체 건수는 X-Total-Count 헤더."""
    rows, total = run_records.list_traces(
        owner, limit=limit, offset=offset, search=search, source=source, errors_only=errors_only, trace_id=trace_id,
    )
    response.headers["X-Total-Count"] = str(total)
    return rows


@router.get("/traces/{trace_id}")
def trace(trace_id: str, owner: Owner) -> list[dict]:
    with http_errors():
        return load_trace_for_owner(trace_id, owner)
