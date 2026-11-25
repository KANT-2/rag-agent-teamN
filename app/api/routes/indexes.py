"""인덱스: 목록·빌드(작업 큐), 벡터 행 ↔ 청크·원문 출처."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from app.api.deps import OpenAIKey, Owner, actor, http_errors
from app.pipeline.index_store import visible_chunk_provenance, visible_vector_row
from app.storage.index_records import list_indexes
from app.experiments import shared_indexes
from app.workers.worker import queue_index_build

router = APIRouter()


@router.get("/indexes")
def indexes() -> list[dict]:
    """팀 인덱스 목록 (개인 작업에서 만든 인덱스는 빼고, 실패·이전 형식 인덱스도 상태와 함께)."""
    return list_indexes(status=None)


class BuildRequest(BaseModel):
    config: dict[str, Any] = {}
    user: str = "api"  # 로그인하지 않은 스크립트가 남길 이름


@router.post("/indexes")
def build(req: BuildRequest, request: Request, key: OpenAIKey = None) -> dict:
    with http_errors():
        return {"job_id": queue_index_build(req.config, actor(request, req.user), key)}


@router.get("/indexes/sources")
def shared_index_sources(owner: Owner, offset: Annotated[int, Query(ge=0)] = 0,
                         limit: Annotated[int, Query(ge=1, le=100)] = 6, search: str = "") -> dict:
    with http_errors():
        return shared_indexes.list_sources(owner, offset=offset, limit=limit, search=search)


@router.post("/indexes/from-results", status_code=202)
def share_saved_results(req: shared_indexes.SharedIndexRequest, owner: Owner) -> dict:
    with http_errors():
        job = shared_indexes.enqueue(req, owner)
        return {"job_id": job["job_id"], "status": job["status"]}


@router.get("/indexes/{index_version}/vectors/{row}")
def index_vector(index_version: str, row: int, owner: Owner) -> dict:
    """벡터 한 행(0부터)의 출처: 청크, 문서·쪽·섹션·문자 위치, 적용 모델, 임베딩에 넣은 텍스트."""
    with http_errors():
        try:
            return visible_vector_row(index_version, owner, row)
        except IndexError as exc:
            raise HTTPException(416, str(exc)) from exc


@router.get("/indexes/{index_version}/provenance")
def index_provenance(index_version: str, chunk_id: Annotated[list[str], Query(max_length=200)],
                     owner: Owner) -> list[dict]:
    """청크 ID 들 → 벡터 행과 출처 (Trace 결과 목록 등에서 한 번에 조회)."""
    with http_errors():
        return visible_chunk_provenance(index_version, owner, chunk_id)
