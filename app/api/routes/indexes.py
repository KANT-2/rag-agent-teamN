"""인덱스: 목록·빌드(작업 큐), 벡터 행 ↔ 청크·원문 출처."""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from app.api.deps import Owner, actor, http_errors
from app.config import PipelineConfig
from app.pipeline.index_store import (
    index_is_visible,
    list_indexes,
    rows_for_chunks,
    vector_provenance,
)
from app.workers.worker import enqueue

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
        cfg = PipelineConfig.model_validate(req.config)
    return {"job_id": enqueue("build_index", {"config_yaml": cfg.to_yaml()}, actor(request, req.user))}


def _visible(index_version: str, owner: str) -> None:
    if not index_is_visible(index_version, owner):
        raise HTTPException(404, "인덱스를 찾을 수 없습니다.")


@router.get("/indexes/{index_version}/vectors/{row}")
def index_vector(index_version: str, row: int, owner: Owner) -> dict:
    """벡터 한 행(0부터)의 출처: 청크, 문서·쪽·섹션·문자 위치, 적용 모델, 임베딩에 넣은 텍스트."""
    _visible(index_version, owner)
    try:
        return vector_provenance(index_version, [row])[0]
    except IndexError as exc:
        raise HTTPException(416, str(exc)) from exc
    except ValueError as exc:  # 준비되지 않은 인덱스
        raise HTTPException(404, str(exc)) from exc


@router.get("/indexes/{index_version}/provenance")
def index_provenance(index_version: str, chunk_id: Annotated[list[str], Query(max_length=200)],
                     owner: Owner) -> list[dict]:
    """청크 ID 들 → 벡터 행과 출처 (Trace 결과 목록 등에서 한 번에 조회)."""
    _visible(index_version, owner)
    with http_errors():
        try:
            return vector_provenance(index_version, rows_for_chunks(index_version, chunk_id))
        except ValueError as exc:  # 준비되지 않은 인덱스
            raise KeyError(str(exc)) from exc
