"""로그인 없이 읽는 접속 정보."""
from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.api.auth import google_settings, google_user
from app.config import get_settings

router = APIRouter()


@router.get("/session")
def session(request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    google = google_settings(request)
    info = {"authentication_required": google is not None, "server_openai": bool(get_settings().openai_api_key)}
    if google is not None:
        user = google_user(request)
        info.update(google_enabled=True, google_user=user["email"] if user else None)
    return info
