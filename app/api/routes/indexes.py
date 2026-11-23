"""인덱스: 목록·빌드(작업 큐), 벡터 행 ↔ 청크·원문 출처."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from app.api.deps import Owner, actor, http_errors
from app.pipeline.index_store import list_indexes, visible_chunk_provenance, visible_vector_row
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
def build(req: BuildRequest, request: Request) -> dict:
    with http_errors():
        return {"job_id": queue_index_build(req.config, actor(request, req.user))}


@router.get("/indexes/{index_version}/vectors/{row}")
def index_vector(index_version: str, row: int, owner: Owner) -> dict:
    """벡터 한 행(0부터)의 출처: 청크, 문서·쪽·섹션·문자 위치, 적용 모델, 임베딩에 넣은 텍스트."""
    with http_errors():
        try:
            return visible_vector_row(index_version, owner, row)
        except IndexError as exc:
            raise HTTPException(416, str(exc)) from exc
        except ValueError as exc:  # 준비되지 않은 인덱스
            raise HTTPException(404, str(exc)) from exc


@router.get("/indexes/{index_version}/provenance")
def index_provenance(index_version: str, chunk_id: Annotated[list[str], Query(max_length=200)],
                     owner: Owner) -> list[dict]:
    """청크 ID 들 → 벡터 행과 출처 (Trace 결과 목록 등에서 한 번에 조회)."""
    with http_errors():
        try:
            return visible_chunk_provenance(index_version, owner, chunk_id)
        except ValueError as exc:  # 준비되지 않은 인덱스
            raise KeyError(str(exc)) from exc
