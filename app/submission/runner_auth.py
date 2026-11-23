"""팀의 공식 Runner 인증 설정. 발급한 토큰의 해시만 보관한다."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from app.storage.models import RunnerAuth

import hashlib
import hmac
import os
import secrets

from app.errors import Conflict
from app.schemas.models import utcnow
from app.storage import db
from app.submission import selection


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _settings() -> tuple[str | None, str | None]:
    row = db.row(select(RunnerAuth.token_digest, RunnerAuth.issued_at).where(RunnerAuth.id == 1))
    if row is not None:
        return row["token_digest"], row["issued_at"]
    configured = os.getenv("RAG_RUNNER_BEARER_TOKEN", "").strip()
    return (_digest(configured) if configured else None), None


def _save(token_digest: str | None, issued_at: str | None) -> None:
    with db.transaction():
        if selection.active_submission() is not None:
            raise Conflict("평가가 진행 중인 동안 Runner 인증을 변경할 수 없습니다.")
        statement = insert(RunnerAuth).values(id=1, token_digest=token_digest, issued_at=issued_at)
        db.execute(statement.on_conflict_do_update(index_elements=[RunnerAuth.id], set_={
            "token_digest": statement.excluded.token_digest, "issued_at": statement.excluded.issued_at}))


def authorized(token: str | None) -> bool:
    expected, _ = _settings()
    return expected is None or (token is not None and hmac.compare_digest(_digest(token), expected))


def status() -> dict:
    digest, issued_at = _settings()
    return {"configured": digest is not None, "issued_at": issued_at}


def issue() -> dict:
    token = "rrun_" + secrets.token_urlsafe(32)
    issued_at = utcnow().isoformat()
    _save(_digest(token), issued_at)
    return {"token": token, "configured": True, "issued_at": issued_at}


def disable() -> None:
    _save(None, None)
