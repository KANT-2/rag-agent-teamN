"""로그인 없이 읽는 접속 정보."""
from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.api.auth import google_settings, google_subject, google_user
from app.config import get_settings
from app.storage import personal_openai, team_members

router = APIRouter()


@router.get("/session")
def session(request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    google = google_settings(request)
    info = {"authentication_required": google is not None, "server_openai": bool(get_settings().openai_api_key)}
    if google is not None:
        user = google_user(request)
        subject = google_subject(request)
        info.update(google_enabled=True, google_user=user["email"] if user else None,
                    personal_openai=bool(subject and personal_openai.configured(subject)))
    if not google or info.get("google_user"):
        info["profile"] = team_members.profile(info.get("google_user") or "local")
    return info
