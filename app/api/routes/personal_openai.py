"""본인 실험용 OpenAI 키 연결. 계정·키 원문은 응답하지 않는다."""
from typing import Annotated, Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool

from app.api.auth import google_subject
from app.api.deps import browser_session_only, http_errors, read_openai_key_body
from app.storage import personal_openai


class _PrivateKeyRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def no_store(request: Request) -> Response:
            try:
                response = await handler(request)
            except HTTPException as exc:
                exc.headers = {**(exc.headers or {}), "Cache-Control": "no-store"}
                raise
            response.headers["Cache-Control"] = "no-store"
            return response

        return no_store


def _subject(request: Request) -> str:
    browser_session_only(request)
    subject = google_subject(request)
    if not subject:
        raise HTTPException(401, "개인 OpenAI 키를 연결하려면 Google로 로그인해 주세요.")
    return subject


async def _read_key(request: Request) -> str:
    return await read_openai_key_body(request, "개인 OpenAI API 키를 확인하세요.")


router = APIRouter(prefix="/personal-openai-key", route_class=_PrivateKeyRoute)
Subject = Annotated[str, Depends(_subject)]
Key = Annotated[str, Depends(_read_key)]


@router.get("")
def status(subject: Subject) -> dict:
    return {"configured": personal_openai.configured(subject)}


@router.put("")
async def save(subject: Subject, key: Key) -> dict:
    with http_errors():
        return {"configured": await run_in_threadpool(personal_openai.set_key, subject, key)}


@router.delete("", status_code=204)
def remove(subject: Subject) -> Response:
    personal_openai.revoke(subject)
    return Response(status_code=204)
