"""개인 API 키: 로그인한 사람이 발급받아 스크립트나 다른 사람(튜터님 등)이 API 를 부를 때 쓴다.

    Authorization: Bearer <키>

- 한 사람(owner)당 키 하나. 다시 발급하면 예전 키는 그 자리에서 무효가 된다.
- DB 에는 키 원문이 아니라 SHA-256 해시만 둔다. 원문은 발급 응답에 한 번만 나온다.
- 키로 들어온 요청은 키를 발급한 사람(owner)의 요청으로 처리한다 (같은 기록).
- 키는 만료일(RAG_API_KEY_TTL_DAYS, 기본 30일)이 지나면 쓸 수 없다. 마지막으로 쓴 시각을 남긴다.
"""
from __future__ import annotations

from sqlalchemy import delete, select, update
from app.storage.models import ApiKey

import hashlib
import secrets
from datetime import datetime, timedelta

from app.config import get_settings
from app.schemas.models import utcnow
from app.storage import db

PREFIX = "rlab_"  # OpenAI 키(sk-…)와 헷갈리지 않게 붙이는 머리글자
TOUCH_EVERY = timedelta(minutes=1)  # 마지막 사용 시각은 1분에 한 번만 고쳐 쓴다 (요청마다 DB 쓰기를 하지 않게)


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def issue(owner: str, hosted_domain: str | None = None) -> dict:
    key = PREFIX + secrets.token_urlsafe(32)
    digest, now = _digest(key), utcnow()
    record = {"fingerprint": digest[:8], "created_at": now.isoformat(),
              "expires_at": (now + timedelta(days=get_settings().api_key_ttl_days)).isoformat()}
    with db.transaction() as session:
        session.execute(delete(ApiKey).where(ApiKey.owner == owner))
        session.add(ApiKey(owner=owner, digest=digest, hosted_domain=hosted_domain, **record))
    return {"key": key, **record, "last_used_at": None, "expired": False, **limits()}


def limits() -> dict:
    return {"ttl_days": get_settings().api_key_ttl_days}


def info(owner: str) -> dict:
    row = db.row(select(ApiKey.fingerprint, ApiKey.created_at, ApiKey.expires_at, ApiKey.last_used_at)
                 .where(ApiKey.owner == owner))
    return {"exists": True, **row, "expired": _expired(row["expires_at"]), **limits()} if row else {"exists": False, **limits()}


def revoke(owner: str) -> bool:
    return db.execute(delete(ApiKey).where(ApiKey.owner == owner)) > 0


def lookup(key: str) -> dict | None:
    if not key.startswith(PREFIX) or len(key) > 200:
        return None
    digest = _digest(key)
    row = db.row(select(ApiKey.owner, ApiKey.hosted_domain, ApiKey.expires_at, ApiKey.last_used_at)
                 .where(ApiKey.digest == digest))
    if row is None or _expired(row["expires_at"]):
        return None
    now = utcnow()
    if row["last_used_at"] is None or now - datetime.fromisoformat(row["last_used_at"]) >= TOUCH_EVERY:
        db.execute(update(ApiKey).where(ApiKey.digest == digest).values(last_used_at=now.isoformat()))
    return {"owner": row["owner"], "hosted_domain": row["hosted_domain"]}


def _expired(expires_at: str) -> bool:
    return utcnow() >= datetime.fromisoformat(expires_at)
