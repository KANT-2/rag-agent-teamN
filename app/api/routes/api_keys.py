"""개인 API 키 발급·재발급·폐기. 로그인한 브라우저에서만 쓴다 (API 키로는 키를 다룰 수 없다).

발급한 키는 Authorization: Bearer <키> 로 다른 /api 주소를 부를 때 쓴다. 키로 들어온 요청은 발급한 사람의 요청이다.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from app.api.auth import google_user
from app.api.deps import Owner, browser_session_only
from app.storage import api_keys

router = APIRouter(prefix="/api-key", dependencies=[Depends(browser_session_only)])


@router.get("")
def show_api_key(owner: Owner, response: Response) -> dict:
    """지금 키가 있는지, 구별 표시와 발급 시각 (키 원문은 다시 보여 주지 않는다)."""
    response.headers["Cache-Control"] = "private, no-store"
    return api_keys.info(owner)


@router.post("")
def issue_api_key(owner: Owner, request: Request, response: Response) -> dict:
    """새 키를 발급한다. 있던 키는 바로 무효가 된다 (재발급). 응답의 key 는 이번 한 번만 볼 수 있다."""
    response.headers["Cache-Control"] = "no-store"
    return api_keys.issue(owner, (google_user(request) or {}).get("hd"))


@router.delete("", status_code=204)
def revoke_api_key(owner: Owner) -> Response:
    api_keys.revoke(owner)
    return Response(status_code=204)
