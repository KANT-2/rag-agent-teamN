"""API 라우터가 함께 쓰는 의존성·오류 변환."""
from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request
from pydantic import ValidationError

from app.api.auth import (
    bearer_token,
    current_owner,
    google_settings,
    google_subject,
    google_user,
    require_same_origin,
)
from app.api.http import read_body
from sqlalchemy.exc import NoResultFound
from app.errors import Conflict
from app.schemas.errors import readable_errors
from app.storage import credentials, personal_openai

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def public_record_reading() -> bool:
    return os.getenv("RAG_PUBLIC_RECORDS") == "1"


def browser_access(request: Request) -> None:
    """Google 세션과 같은 출처로 브라우저 API에 접근한다. 폐기한 개인 키는 인증하지 않는다."""
    token = bearer_token(request)
    if token is not None and token.startswith("rlab_"):
        raise HTTPException(401, "개인 실험실 API 키는 폐기되었습니다. 브라우저에서 Google로 로그인해 주세요.",
                            headers={"WWW-Authenticate": "Bearer"})
    google = google_settings(request)
    if google is None and public_record_reading():
        raise HTTPException(401, "관리 기능은 로그인한 계정으로만 사용할 수 있습니다.")
    if google is not None:
        if not google_user(request):
            raise HTTPException(401, "Google 로그인이 필요합니다.")
        if request.method not in SAFE_METHODS:
            require_same_origin(request, google)


def openai_key(request: Request, x_openai_api_key: str | None = Header(None),
               x_use_saved_openai_key: str | None = Header(None)) -> str | None:
    """요청에 직접 넣은 키 또는 Google 세션의 작업용 키를 사용한다."""
    if x_openai_api_key and (not x_openai_api_key.isascii() or not x_openai_api_key.isprintable()
                            or any(char.isspace() for char in x_openai_api_key)):
        raise HTTPException(400, "공백 없이 OpenAI API 키를 입력하세요.")
    if x_openai_api_key or x_use_saved_openai_key != "1":
        return x_openai_api_key
    subject = google_subject(request)
    if not subject:
        raise HTTPException(401, "저장한 개인 OpenAI 키를 쓰려면 Google 로그인이 필요합니다.")
    try:
        key = personal_openai.read(subject)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not key:
        raise HTTPException(422, "설정에서 본인의 개인 OpenAI API 키를 연결한 뒤 다시 실행하세요.")
    return key


async def read_openai_key_body(request: Request, detail: str) -> str:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON 형식으로 키를 입력하세요.")
    raw = await read_body(request, 4096)
    if raw is None:
        raise HTTPException(413, detail)
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(422, detail) from None
    key = body.get("key") if isinstance(body, dict) else None
    if not credentials.valid_api_key(key):
        raise HTTPException(422, detail)
    return key


OpenAIKey = Annotated[str | None, Depends(openai_key)]
Owner = Annotated[str, Depends(current_owner)]  # 로그인 계정 이메일 (로그인을 끄면 "local")


class ErrorResponse(HTTPException):
    """detail(문자열) 옆에 다른 값도 함께 보내는 오류 응답 (main.py 의 처리기가 본문을 만든다)."""

    def __init__(self, status_code: int, detail: str, extra: dict[str, Any]):
        super().__init__(status_code, detail)
        self.extra = extra


@contextmanager
def http_errors() -> Iterator[None]:
    """도메인 오류 → HTTP 오류. NoResultFound 404 · Conflict 409 · 입력 검사(ValidationError)·값 오류 422.
    오류 본문은 언제나 {"detail": "사용자에게 보일 문구"} 이고, Conflict 의 details 는 그 옆에 붙는다.
    그 밖의 예외(KeyError·FileNotFoundError·RuntimeError 등)는 코드 버그이므로 500 으로 둔다."""
    try:
        yield
    except NoResultFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except Conflict as exc:
        if exc.details:
            raise ErrorResponse(409, str(exc), exc.details) from exc
        raise HTTPException(409, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(422, "; ".join(readable_errors(exc))) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def browser_session_only(request: Request) -> None:
    """제출·개인 OpenAI 설정은 브라우저 세션의 권한과 같은 출처 규칙을 따른다."""
    browser_access(request)
