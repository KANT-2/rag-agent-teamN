"""로그인한 계정에서 작업용 OpenAI 키를 등록하거나 삭제한다."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.auth import google_subject
from app.api.deps import browser_session_only, http_errors, read_openai_key_body
from app.storage import personal_openai

router = APIRouter(prefix="/personal-openai-key", dependencies=[Depends(browser_session_only)])


def signed_in_subject(request: Request) -> str:
    subject = google_subject(request)
    if not subject:
        raise HTTPException(401, "Google 로그인이 필요합니다.")
    return subject


Subject = Annotated[str, Depends(signed_in_subject)]


@router.put("")
async def save_key(request: Request, subject: Subject, response: Response) -> dict:
    key = await read_openai_key_body(request, "작업용 OpenAI API 키를 확인하세요.")
    with http_errors():
        await run_in_threadpool(personal_openai.store, subject, key)
    response.headers["Cache-Control"] = "no-store"
    return {"configured": True}


@router.delete("", status_code=204)
def delete_key(subject: Subject) -> Response:
    personal_openai.delete(subject)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
