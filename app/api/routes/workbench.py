"""단계별 RAG 작업(/rag-work): 팀원 한 명의 작업, 단계 실행(작업 큐), 결과 보기, 비교, MCP 고정 결과."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from app.api.auth import google_user
from app.api.deps import OpenAIKey, Owner, http_errors
from app.core.parsing.pdf_assets import page_png
from app.experiments import workbench
from app.mcp import oauth, snapshots

router = APIRouter(prefix="/rag-work")


def _hosted_domain(request: Request) -> str | None:
    return (google_user(request) or {}).get("hd")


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
def source_page(work_id: str, page: int, owner: Owner) -> Response:
    with http_errors():
        image = page_png(workbench.get_work_pdf(work_id, owner), page)
    return Response(image, media_type="image/png", headers={"Cache-Control": "private, no-cache"})


@router.get("/{work_id}/steps/{stage}")
def detail(work_id: str, stage: str, owner: Owner,
           offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=50)] = 8,
           preview: bool = False, pdf_page: Annotated[int | None, Query(ge=1)] = None) -> dict:
    with http_errors():
        return workbench.detail(work_id, owner, stage, offset, limit, preview, pdf_page)


@router.post("/{work_id}/steps/{stage}")
def run(work_id: str, stage: str, req: workbench.StepRequest, owner: Owner, key: OpenAIKey) -> dict:
    """단계를 이 요청 안에서 끝까지 실행한다 (스크립트·테스트용). 화면은 /start 로 작업 큐에 넣는다."""
    with http_errors():
        return workbench.run(work_id, owner, stage, req, key)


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


# ---------------------------------------------------------------------------
# MCP: 결과를 고정해 외부 AI 도구에서 읽게 한다
#   - 라이브러리 연결(/mcp/connection): 내가 고정한 모든 결과를 읽는 연결 (화면이 쓰는 방식)
#   - 결과 하나 연결(/{work_id}/mcp-snapshots/{id}/approval): 고정 결과 하나만 읽는 연결 (공유용)
# ---------------------------------------------------------------------------
@router.get("/mcp/snapshots")
def mcp_library(owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    return snapshots.library(owner)


@router.post("/mcp/prompts")
def mcp_prompts(req: snapshots.PromptCopyRequest, owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    with http_errors():
        return snapshots.copy_prompts(owner, req)


@router.post("/mcp/connection")
def create_mcp_connection(owner: Owner, request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return oauth.issue_connection(owner, _hosted_domain(request))


@router.delete("/mcp/connection", status_code=204)
def revoke_mcp_library_connections(owner: Owner) -> Response:
    oauth.revoke_connections(owner)
    return Response(status_code=204)


@router.get("/{work_id}/mcp-snapshots")
def mcp_snapshots(work_id: str, owner: Owner) -> dict:
    with http_errors():
        return snapshots.list_pinned(work_id, owner)


@router.post("/{work_id}/mcp-snapshots", status_code=201)
def pin_mcp_snapshot(work_id: str, owner: Owner, req: snapshots.PinRequest) -> dict:
    with http_errors():
        return snapshots.pin(work_id, owner, req)


@router.post("/{work_id}/mcp-snapshots/{snapshot_id}/approval")
def mcp_snapshot_approval(work_id: str, snapshot_id: str, owner: Owner, request: Request,
                          response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with http_errors():
        return oauth.issue_approval(work_id, owner, snapshot_id, _hosted_domain(request))


@router.get("/{work_id}/mcp-snapshots/{snapshot_id}/evidence/{item}")
def mcp_snapshot_evidence(work_id: str, snapshot_id: str, item: str, owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    with http_errors():
        snapshots.lookup(snapshot_id, work_id, owner)
        return snapshots.fetch(snapshot_id, item)


@router.delete("/{work_id}/mcp-snapshots/{snapshot_id}/connections", status_code=204)
def revoke_mcp_connections(work_id: str, snapshot_id: str, owner: Owner) -> Response:
    with http_errors():
        snapshots.revoke(work_id, owner, snapshot_id)
    return Response(status_code=204)
