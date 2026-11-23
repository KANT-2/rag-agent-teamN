"""단계별 RAG 작업(/rag-work): 팀원 한 명의 작업, 단계 실행(작업 큐), 결과 보기, 비교."""
from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response

from app.api.deps import OpenAIKey, Owner, http_errors
from app.api.responses import pdf_image_response
from app.cancellation import DeadlineExceeded
from app.core.parsing.pdf_assets import page_png
from app.experiments import workbench

router = APIRouter(prefix="/rag-work")


@router.get("/catalog")
def catalog() -> dict:
    """단계 목록·기본 설정·PDF 목록 (새 작업 화면)."""
    return workbench.catalog()


@router.get("")
def list_work(owner: Owner) -> list[dict]:
    return workbench.list_work(owner)


@router.post("")
def create(req: workbench.WorkRequest, owner: Owner) -> dict:
    with http_errors():
        return workbench.create(req, owner)


@router.get("/{work_id}")
def get_work(work_id: str, owner: Owner) -> dict:
    with http_errors():
        return workbench.get_work(work_id, owner)


@router.get("/{work_id}/pages/{page}/image", response_class=Response)
def source_page(work_id: str, page: int, owner: Owner, request: Request, filename: str | None = None) -> Response:
    with http_errors():
        return pdf_image_response(request, page_png(workbench.get_work_pdf(work_id, owner, filename), page))


@router.get("/{work_id}/steps/{stage}")
def detail(work_id: str, stage: str, owner: Owner,
           offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=50)] = 8,
           preview: bool = False, pdf_page: Annotated[int | None, Query(ge=1)] = None, filename: str | None = None) -> dict:
    with http_errors():
        return workbench.detail(work_id, owner, stage, offset, limit, preview, pdf_page, filename)


@router.post("/{work_id}/steps/{stage}")
def run(work_id: str, stage: str, req: workbench.StepRequest, owner: Owner, key: OpenAIKey) -> dict:
    """단계를 이 요청 안에서 끝까지 실행한다 (스크립트·테스트용). 화면은 /start 로 작업 큐에 넣는다."""
    with http_errors():
        return workbench.run(work_id, owner, stage, req, key)


@router.get("/{work_id}/steps/{stage}/config")
def stage_config(work_id: str, stage: str, owner: Owner) -> dict:
    with http_errors():
        return workbench.stage_config(work_id, owner, stage)


@router.put("/{work_id}/steps/{stage}/config")
def apply_stage_config(work_id: str, stage: str, req: workbench.StageConfigRequest, owner: Owner) -> dict:
    with http_errors():
        return workbench.apply_stage_config(work_id, owner, stage, req)


@router.post("/{work_id}/steps/{stage}/preview")
def preview_stage(work_id: str, stage: str, req: workbench.StagePreviewRequest, owner: Owner, key: OpenAIKey) -> dict:
    with http_errors():
        try:
            return workbench.preview_stage(work_id, owner, stage, req, key)
        except (DeadlineExceeded, httpx.TimeoutException):
            raise HTTPException(504, "테스트 시간이 초과되었습니다. 다시 실행해 주세요.") from None
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                raise HTTPException(422, "접속 설정의 작업용 OpenAI API 키와 모델 권한을 확인하세요.") from None
            raise HTTPException(502, "모델 요청에 실패했습니다. 다시 실행해 주세요.") from None
        except httpx.RequestError:
            raise HTTPException(502, "모델 서버에 연결하지 못했습니다. 다시 실행해 주세요.") from None


@router.get("/{work_id}/steps/{stage}/last-answer")
def last_answer_stage(work_id: str, stage: str, owner: Owner) -> dict:
    with http_errors():
        return workbench.last_answer_stage(work_id, owner, stage)


@router.post("/{work_id}/steps/{stage}/start", status_code=202)
def start(work_id: str, stage: str, req: workbench.StepRequest, owner: Owner, key: OpenAIKey) -> dict:
    with http_errors():
        return workbench.start_job(work_id, owner, stage, req, key)


@router.post("/{work_id}/jobs/{job_id}/cancel")
def cancel(work_id: str, job_id: str, owner: Owner) -> dict:
    with http_errors():
        return workbench.cancel_job(work_id, owner, job_id)


@router.post("/{work_id}/comparison")
def compare(work_id: str, req: workbench.ComparisonRequest, owner: Owner) -> dict:
    """지금 결과를 기준(A)으로 고정한 비교 작업(B)을 만든다."""
    with http_errors():
        return workbench.compare(work_id, owner, req)
