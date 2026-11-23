"""API 라우터가 함께 쓰는 의존성·오류 변환."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, Response
from pydantic import ValidationError

from app.api.auth import (
    current_owner,
    google_settings,
    google_user,
    require_same_origin,
)
from app.errors import Conflict
from app.core.parsing.pdf_assets import page_png
from app.pipeline.validation import readable_errors


def browser_access(request: Request) -> None:
    """Google 로그인을 켰으면 로그인 세션이 있어야 하고, 바꾸는 요청은 같은 출처에서만 받는다."""
    google = google_settings(request)
    if google is not None:
        if not google_user(request):
            raise HTTPException(401, "Google 로그인이 필요합니다.")
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            require_same_origin(request, google)


def openai_key(x_openai_api_key: str | None = Header(None)) -> str | None:
    """브라우저가 보낸 개인 OpenAI 키 (X-OpenAI-Api-Key). 서버에 저장하지 않는다."""
    if x_openai_api_key and (not x_openai_api_key.isascii() or not x_openai_api_key.isprintable()
                            or any(char.isspace() for char in x_openai_api_key)):
        raise HTTPException(400, "공백 없이 OpenAI API 키를 입력하세요.")
    return x_openai_api_key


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
    """기록에 남길 실행자: 로그인했으면 계정 이메일, 아니면 요청에 적은 이름 (스크립트 등)."""
    return (google_user(request) or {}).get("email") or typed


def pdf_image_response(request: Request, path: Path, page: int) -> Response:
    image = page_png(path, page)
    etag = f'"{sha256(image).hexdigest()}"'
    headers = {"Cache-Control": "private, no-cache", "ETag": etag}
    matching = {tag.strip().removeprefix("W/") for tag in request.headers.get("If-None-Match", "").split(",")}
    if etag in matching or "*" in matching:
        return Response(status_code=304, headers=headers)
    return Response(image, media_type="image/png", headers=headers)
