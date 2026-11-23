"""API 라우터가 함께 쓰는 의존성·오류 변환."""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from pydantic import ValidationError

from app.accounts import AccountPolicy
from app.api.auth import (
    API_KEY_OWNER,
    api_key_user,
    bearer_token,
    current_owner,
    google_settings,
    google_subject,
    google_user,
    require_same_origin,
)
from app.errors import Conflict
from app.pipeline.validation import readable_errors
from app.storage import api_keys, credentials, personal_openai

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def browser_access(request: Request) -> None:
    """Google 로그인을 켰으면 로그인 세션이나 개인 API 키(Authorization: Bearer rlab_…)가 있어야 한다.
    로그인 세션으로 바꾸는 요청은 같은 출처에서만 받는다. API 키 요청은 쿠키를 쓰지 않아 출처 검사가 필요 없다."""
    google = google_settings(request)
    token = bearer_token(request)
    # rlab_ 로 시작하는 Bearer 만 개인 API 키로 본다. 다른 Bearer 값(프록시 등)은 무시하고 로그인 세션을 본다.
    if token is not None and token.startswith(api_keys.PREFIX):
        _check_api_key(request, token, google)
        return
    if google is not None:
        if not google_user(request):
            raise HTTPException(401, "Google 로그인이 필요합니다.")
        if request.method not in SAFE_METHODS:
            require_same_origin(request, google)


def _check_api_key(request: Request, token: str, google) -> None:
    """유효한 키로 조회하면 키 주인을 남긴다."""
    found = api_keys.lookup(token)
    # 허용 계정 목록에서 빠진 사람의 키는 더 쓰지 못한다 (로그인과 같은 기준).
    if found is None or (google is not None and not AccountPolicy(
            True, google.allowed_emails, google.allowed_domains).admits(found["owner"], found["hosted_domain"])):
        raise HTTPException(401, "API 키가 맞지 않거나, 폐기되었거나, 만료되었습니다.",
                            headers={"WWW-Authenticate": "Bearer"})
    if request.method not in SAFE_METHODS:
        raise HTTPException(403, "개인 API 키로는 조회만 할 수 있습니다.")
    setattr(request.state, API_KEY_OWNER, found["owner"])


def openai_key(request: Request, x_openai_api_key: str | None = Header(None),
               x_use_saved_openai_key: str | None = Header(None)) -> str | None:
    """요청에 직접 넣은 키 또는 Google 세션의 작업용 키를 사용한다."""
    if x_openai_api_key and (not x_openai_api_key.isascii() or not x_openai_api_key.isprintable()
                            or any(char.isspace() for char in x_openai_api_key)):
        raise HTTPException(400, "공백 없이 OpenAI API 키를 입력하세요.")
    if x_openai_api_key or x_use_saved_openai_key != "1" or api_key_user(request):
        return x_openai_api_key
    subject = google_subject(request)
    if subject:
        try:
            return personal_openai.read(subject)
        except RuntimeError as exc:
            raise HTTPException(422, str(exc)) from None
    return None


async def read_openai_key_body(request: Request, detail: str) -> str:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON 형식으로 키를 입력하세요.")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 4096:
            raise HTTPException(413, detail)
        raw.extend(chunk)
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


@contextmanager
def http_errors(not_found: str | None = None) -> Iterator[None]:
    """도메인 오류 → HTTP 오류. KeyError 404 · Conflict 409 · 설정·값 오류 422.
    not_found 를 주면 404 메시지를 그것으로 바꾼다 (내부 키 이름을 드러내지 않게)."""
    try:
        yield
    except HTTPException:
        raise
    except (KeyError, FileNotFoundError) as exc:
        message = not_found or (exc.args[0] if exc.args and isinstance(exc.args[0], str) else "찾을 수 없습니다.")
        raise HTTPException(404, message) from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(422, "; ".join(readable_errors(exc))) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


def actor(request: Request, typed: str) -> str:
    """기록에 남길 실행자: API 키·로그인 계정 이메일, 둘 다 아니면 요청에 적은 이름 (스크립트 등)."""
    return api_key_user(request) or (google_user(request) or {}).get("email") or typed


def browser_session_only(request: Request) -> None:
    """API 키로 들어온 요청은 막는다 (키 발급·폐기처럼 로그인한 본인만 해야 하는 일)."""
    if api_key_user(request):
        raise HTTPException(403, "이 작업은 API 키로 할 수 없습니다. 브라우저에서 로그인해 주세요.")
