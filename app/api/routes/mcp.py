"""작업 결과의 MCP 고정, 연결, 근거 조회 API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from app.api.auth import google_user
from app.api.deps import Owner, browser_session_only, http_errors
from app.mcp import oauth, snapshots

router = APIRouter(prefix="/rag-work")


def _hosted_domain(request: Request) -> str | None:
    return (google_user(request) or {}).get("hd")


@router.get("/mcp/snapshots")
def mcp_library(owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    return snapshots.library(owner)


@router.post("/mcp/prompts")
def mcp_prompts(req: snapshots.PromptCopyRequest, owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    with http_errors():
        return snapshots.copy_prompts(owner, req)


# 연결·승인 코드를 만드는 두 주소는 로그인한 브라우저에서만 쓴다. API 키로 만들 수 있으면
# 키를 폐기해도 그 코드로 만든 MCP 연결이 남기 때문이다.
@router.post("/mcp/connection", dependencies=[Depends(browser_session_only)])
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


@router.post("/{work_id}/mcp-snapshots/{snapshot_id}/approval", dependencies=[Depends(browser_session_only)])
def mcp_snapshot_approval(work_id: str, snapshot_id: str, owner: Owner, request: Request,
                          response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with http_errors():
        return oauth.issue_approval(work_id, owner, snapshot_id, _hosted_domain(request))


@router.get("/{work_id}/mcp-snapshots/{snapshot_id}/evidence/{item}")
def mcp_snapshot_evidence(work_id: str, snapshot_id: str, item: str, owner: Owner, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    with http_errors():
        return snapshots.fetch(snapshot_id, item, work_id=work_id, owner=owner)


@router.delete("/{work_id}/mcp-snapshots/{snapshot_id}/connections", status_code=204)
def revoke_mcp_connections(work_id: str, snapshot_id: str, owner: Owner) -> Response:
    with http_errors():
        snapshots.revoke(work_id, owner, snapshot_id)
    return Response(status_code=204)
