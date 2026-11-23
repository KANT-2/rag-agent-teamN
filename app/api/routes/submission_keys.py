"""로그인한 Web 사용자의 채점용 키와 Runner 인증 관리."""
from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.deps import browser_session_only, http_errors
from app.submission import grading_key, runner_auth

router = APIRouter(prefix="/submissions", dependencies=[Depends(browser_session_only)])


async def _read_key(request: Request) -> str:
    detail = "채점용 OpenAI API 키를 확인하세요."
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON 형식으로 키를 입력하세요.")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 4096:
            raise HTTPException(413, detail)
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(422, detail) from None
    key = body.get("key") if isinstance(body, dict) else None
    if not isinstance(key, str) or not grading_key.valid_key(key):
        raise HTTPException(422, detail)
    return key


@router.get("/grading-key")
def get_grading_key_status() -> dict:
    with http_errors():
        return {"configured": grading_key.grading_key_status()}


Key = Annotated[str, Depends(_read_key)]


@router.put("/grading-key")
async def update_grading_key(key: Key) -> dict:
    with http_errors():
        return {"configured": await run_in_threadpool(grading_key.set_grading_key, key)}


@router.get("/runner-bearer")
def runner_bearer_status(response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return runner_auth.status()


@router.post("/runner-bearer")
def issue_runner_bearer(response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with http_errors():
        return runner_auth.issue()


@router.delete("/runner-bearer", status_code=204)
def disable_runner_bearer() -> Response:
    with http_errors():
        runner_auth.disable()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
