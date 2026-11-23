"""질의 실행과 그 기록: 실행(run)·Trace 목록과 상세."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel

from app.api.deps import OpenAIKey, Owner, actor, http_errors
from app.observability.tracer import load_trace
from app.pipeline.online import run_query
from app.pipeline.resolve import config_for_index
from app.storage import access, db
from app.storage.artifacts import read_json

router = APIRouter()


class QueryRequest(BaseModel):
    question: str
    index_version: str
    config: dict[str, Any] = {}
    quick: dict[str, Any] | None = None  # 빠른 조정 {method, top_k, rerank, model_filter} (마지막 검색 단계·후처리에 적용)
    user: str = "api"                    # 로그인하지 않은 스크립트가 남길 이름
    generate: bool = True
    include_context: bool = False
    gold_pages: list[tuple[str, int]] | None = None


@router.post("/query")
def query(req: QueryRequest, key: OpenAIKey, request: Request) -> dict:
    with http_errors():
        cfg, notes = config_for_index(req.config, req.index_version, req.quick)
    out = run_query(req.question, cfg, req.index_version, actor(request, req.user),
                    generate=req.generate, gold_pages=req.gold_pages, openai_api_key=key,
                    include_context=req.include_context)
    return {**out, "config_notes": notes}


_RUN_VISIBLE = access.trace_visible("runs.trace_id")


@router.get("/runs")
def runs(response: Response, owner: Owner, limit: Annotated[int, Query(ge=1, le=500)] = 50,
         offset: Annotated[int, Query(ge=0)] = 0, experiment_id: str | None = None,
         source: Literal["all", "manual", "experiment"] = "all", search: str = "", status: str = "") -> list[dict]:
    """실행 목록. source: all | manual(직접 실행) | experiment(실험 배치). 전체 건수는 X-Total-Count 헤더.
    experiment_id 를 주면 그 실험의 지금 결과(마지막 실행 시도)만."""
    where, params = [_RUN_VISIBLE], [owner]
    if experiment_id:
        where.append("experiment_id=? AND experiment_attempt IS "
                     "(SELECT active_attempt FROM experiments e WHERE e.experiment_id=runs.experiment_id)")
        params.append(experiment_id)
    if source == "manual":
        where.append("experiment_id IS NULL")
    elif source == "experiment":
        where.append("experiment_id IS NOT NULL")
    if search.strip():
        where.append("question LIKE ?")
        params.append(f"%{search.strip()}%")
    if status:
        where.append("status=?")
        params.append(status)
    clause = " WHERE " + " AND ".join(where)
    total = db.get_conn().execute(f"SELECT COUNT(*) FROM runs{clause}", tuple(params)).fetchone()[0]
    response.headers["X-Total-Count"] = str(total)
    return db.query(f"SELECT * FROM runs{clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (*params, limit, offset), json_cols=("summary",))


@router.get("/runs/{run_id}")
def run_detail(run_id: str, owner: Owner) -> dict:
    rows = db.query(f"SELECT * FROM runs WHERE run_id=? AND {_RUN_VISIBLE}", (run_id, owner))
    if not rows:
        raise HTTPException(404, "실행 기록을 찾을 수 없습니다.")
    result = read_json(rows[0]["result_path"]) if rows[0]["result_path"] else None
    return {"run": rows[0], "result": result}


# Trace 한 건 = 그 trace_id 의 단계들. 질의 실행이면 runs 와 이어진다.
_TRACE_ROWS = (
    "WITH t AS (SELECT trace_id, MIN(start_time) AS started_at, MIN(run_id) AS run_id, "
    "MIN(stage_type) AS stage_type, COUNT(*) AS stages, MAX(status = 'error') AS has_error, "
    "MAX(CASE WHEN parent_stage_id IS NULL THEN duration_ms END) AS total_ms "
    "FROM stage_traces GROUP BY trace_id) "
    "SELECT t.*, r.question, r.experiment_id, r.status AS run_status, r.index_version"
    " FROM t LEFT JOIN runs r ON r.run_id = t.run_id"
)


@router.get("/traces")
def traces(response: Response, owner: Owner, limit: Annotated[int, Query(ge=1, le=200)] = 100,
           offset: Annotated[int, Query(ge=0)] = 0, search: str = "",
           source: Literal["all", "manual", "experiment", "index"] = "all", errors_only: bool = False) -> list[dict]:
    """Trace 목록(최근 순). 질문·오류 여부·전체 시간을 함께 준다. 전체 건수는 X-Total-Count 헤더."""
    where, params = [access.trace_visible("t.trace_id")], [owner]
    if source == "manual":
        where.append("t.stage_type = 'online' AND r.experiment_id IS NULL")
    elif source == "experiment":
        where.append("r.experiment_id IS NOT NULL")
    elif source == "index":
        where.append("t.stage_type = 'offline'")
    if search.strip():
        where.append("r.question LIKE ?")
        params.append(f"%{search.strip()}%")
    if errors_only:
        where.append("(t.has_error = 1 OR r.status = 'error')")
    clause = " WHERE " + " AND ".join(where)
    total = db.get_conn().execute(f"SELECT COUNT(*) FROM ({_TRACE_ROWS}{clause})", tuple(params)).fetchone()[0]
    response.headers["X-Total-Count"] = str(total)
    return db.query(f"{_TRACE_ROWS}{clause} ORDER BY t.started_at DESC LIMIT ? OFFSET ?", (*params, limit, offset))


@router.get("/traces/{trace_id}")
def trace(trace_id: str, owner: Owner) -> list[dict]:
    if not db.get_conn().execute(f"SELECT {access.trace_visible('?')}", (trace_id, owner)).fetchone()[0]:
        raise HTTPException(404, "실행 기록을 찾을 수 없습니다.")
    return load_trace(trace_id)
