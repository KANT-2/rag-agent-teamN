"""OpenAI 호환 API 의 모델 목록을 가져와 SQLite 에 하루 동안 보관한다 (실행 키·주소별로 따로)."""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert
from app.storage.models import ModelCatalog

import hashlib
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import get_settings
from app.storage import db

MODEL_LIST_TTL = 24 * 60 * 60


def _fetch_model_names(url: str, key: str) -> tuple[str, list[str]]:
    try:
        response = httpx.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=8)
        if response.status_code in (401, 403):
            return "denied", []
        response.raise_for_status()
        rows = response.json()["data"]
        if not isinstance(rows, list):
            raise ValueError("Expected a list of models")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return "unavailable", []
    return "ok", sorted({row["id"] for row in rows if isinstance(row, dict)
                         and isinstance(row.get("id"), str) and row["id"]})


def _model_options(names: list[str]) -> dict:
    # The list endpoint has no per-endpoint capabilities. Recognize embedding IDs
    # and omit dedicated speech, image and moderation families from chat suggestions.
    embeddings = [name for name in names if name.startswith("text-embedding-")]
    non_chat_prefixes = ("text-embedding-", "dall-e-", "gpt-image-", "chatgpt-image-", "whisper-", "tts-",
                         "omni-moderation-", "text-moderation-", "gpt-realtime", "gpt-audio", "sora-")
    non_chat_parts = ("-realtime", "-audio-preview", "-transcribe", "-tts", "-deep-research")
    chat = [name for name in names if not name.startswith(non_chat_prefixes)
            and not any(part in name for part in non_chat_parts)]
    return {"options": chat, "embedding_options": embeddings}


def openai_model_catalog(*, openai_api_key: str | None = None, refresh: bool = False) -> dict[str, Any]:
    """Read or refresh the shared catalog for the execution credential and endpoint."""
    settings = get_settings()
    default = settings.openai_model
    configured = [default, settings.openai_model_b]
    fallback = {"default": default,
                "options": list(dict.fromkeys(name for name in configured if name and not openai_api_key)),
                "embedding_options": []}
    base_url, key = settings.openai_endpoint(openai_api_key)
    if not key:
        return {**fallback, "status": "key_required"}
    url = f"{base_url.rstrip('/')}/models"
    cache_key = hashlib.sha256(f"{url}\0{key}".encode()).hexdigest()
    requested_at = time.time()
    query = select(ModelCatalog.fetched_at, ModelCatalog.models).where(ModelCatalog.cache_key == cache_key)

    def usable(row) -> bool:
        return row is not None and (row["fetched_at"] >= requested_at if refresh
                                    else time.time() < row["fetched_at"] + MODEL_LIST_TTL)

    def response(row, *, stale: bool = False) -> dict:
        fetched_at = row["fetched_at"]
        return {"default": default, **_model_options(row["models"]), "status": "ok", "stale": stale,
                "fetched_at": datetime.fromtimestamp(fetched_at, timezone.utc).isoformat(),
                "expires_at": datetime.fromtimestamp(fetched_at + MODEL_LIST_TTL, timezone.utc).isoformat()}

    row = db.row(query)
    if usable(row):
        return response(row)
    with db.operation_lock("openai_model_catalogs", cache_key, timeout=10) as acquired:
        row = db.row(query)
        if usable(row):
            return response(row)
        if not acquired:
            return response(row, stale=True) if row else {**fallback, "status": "unavailable"}
        status, names = _fetch_model_names(url, key)
        if status == "unavailable" and row:
            return response(row, stale=True)
        if status == "denied":
            db.execute(delete(ModelCatalog).where(ModelCatalog.cache_key == cache_key))
        if status != "ok":
            return {**fallback, "status": status}
        fetched = {"fetched_at": time.time(), "models": names}
        statement = insert(ModelCatalog).values(cache_key=cache_key, **fetched)
        db.execute(statement.on_conflict_do_update(index_elements=[ModelCatalog.cache_key], set_={
            "fetched_at": statement.excluded.fetched_at, "models": statement.excluded.models}))
    return response(fetched)
