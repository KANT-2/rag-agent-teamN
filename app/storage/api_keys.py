"""개인 API 키: 로그인한 사람이 발급받아 스크립트나 다른 사람(튜터님 등)이 API 를 부를 때 쓴다.

    Authorization: Bearer <키>

- 한 사람(owner)당 키 하나. 다시 발급하면 예전 키는 그 자리에서 무효가 된다.
- DB 에는 키 원문이 아니라 SHA-256 해시만 둔다. 원문은 발급 응답에 한 번만 나온다.
- 키로 들어온 요청은 키를 발급한 사람(owner)의 요청으로 처리한다 (같은 기록).
- 키는 만료일(RAG_API_KEY_TTL_DAYS, 기본 30일)이 지나면 쓸 수 없다. 마지막으로 쓴 시각을 남긴다.
- 질문(/api/query)은 키 하나로 1시간에 RAG_API_KEY_QUERIES_PER_HOUR 번까지 (서버 OpenAI 키 비용 보호).
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from app.config import get_settings
from app.schemas.models import utcnow
from app.storage import db

PREFIX = "rlab_"  # OpenAI 키(sk-…)와 헷갈리지 않게 붙이는 머리글자
TOUCH_EVERY = timedelta(minutes=1)  # 마지막 사용 시각은 1분에 한 번만 고쳐 쓴다 (요청마다 DB 쓰기를 하지 않게)
WINDOW = timedelta(hours=1)  # 질문 횟수를 세는 구간


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def issue(owner: str, hosted_domain: str | None = None) -> dict:
    """새 키를 만들고 예전 키를 지운다. 응답의 key 는 다시 볼 수 없다."""
    key = PREFIX + secrets.token_urlsafe(32)
    digest = _digest(key)
    now = utcnow()
    record = {"fingerprint": digest[:8], "created_at": now.isoformat(),
              "expires_at": (now + timedelta(days=get_settings().api_key_ttl_days)).isoformat()}
    with db.transaction() as conn:
        conn.execute("DELETE FROM api_keys WHERE owner=?", (owner,))
        conn.execute(
            "INSERT INTO api_keys (owner, digest, fingerprint, hosted_domain, created_at, expires_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (owner, digest, record["fingerprint"], hosted_domain, record["created_at"], record["expires_at"]),
        )
    return {"key": key, **record, "last_used_at": None, "expired": False, **limits()}


def limits() -> dict:
    """화면에 보여 줄 키 규칙: 며칠 동안 쓸 수 있는지, 1시간에 질문 몇 번인지 (0 이면 제한 없음)."""
    settings = get_settings()
    return {"ttl_days": settings.api_key_ttl_days, "queries_per_hour": settings.api_key_queries_per_hour}


def info(owner: str) -> dict:
    """지금 키가 있는지와 구별 표시·발급·만료·마지막 사용 시각 (키 원문은 돌려주지 않는다)."""
    row = db.get_conn().execute(
        "SELECT fingerprint, created_at, expires_at, last_used_at FROM api_keys WHERE owner=?", (owner,)).fetchone()
    if row is None:
        return {"exists": False, **limits()}
    return {"exists": True, **dict(row), "expired": _expired(row["expires_at"]), **limits()}


def revoke(owner: str) -> bool:
    with db.transaction() as conn:
        return conn.execute("DELETE FROM api_keys WHERE owner=?", (owner,)).rowcount > 0


def lookup(key: str) -> dict | None:
    """키가 맞고 만료되지 않았으면 {"owner", "hosted_domain"}, 아니면 None. 마지막 사용 시각도 남긴다."""
    if not key.startswith(PREFIX) or len(key) > 200:
        return None
    digest = _digest(key)
    row = db.get_conn().execute(
        "SELECT owner, hosted_domain, expires_at, last_used_at FROM api_keys WHERE digest=?", (digest,)).fetchone()
    if row is None or _expired(row["expires_at"]):
        return None
    now = utcnow()
    if row["last_used_at"] is None or now - datetime.fromisoformat(row["last_used_at"]) >= TOUCH_EVERY:
        with db.transaction() as conn:
            conn.execute("UPDATE api_keys SET last_used_at=? WHERE digest=?", (now.isoformat(), digest))
    return {"owner": row["owner"], "hosted_domain": row["hosted_domain"]}


def take_query(owner: str) -> int:
    """질문 한 번을 센다. 된다면 0, 1시간 한도를 넘었으면 다시 할 수 있을 때까지 남은 초."""
    limit = get_settings().api_key_queries_per_hour
    if limit == 0:
        return 0
    now = utcnow()
    with db.transaction() as conn:
        row = conn.execute("SELECT window_start, window_count FROM api_keys WHERE owner=?", (owner,)).fetchone()
        if row is None:
            return 0  # 방금 폐기된 키: 다음 요청부터 lookup 에서 막힌다
        start = datetime.fromisoformat(row["window_start"]) if row["window_start"] else None
        if start is None or now - start >= WINDOW:
            conn.execute("UPDATE api_keys SET window_start=?, window_count=1 WHERE owner=?", (now.isoformat(), owner))
            return 0
        if row["window_count"] >= limit:
            return max(1, int((start + WINDOW - now).total_seconds()))
        conn.execute("UPDATE api_keys SET window_count=window_count+1 WHERE owner=?", (owner,))
        return 0


def _expired(expires_at: str) -> bool:
    return utcnow() >= datetime.fromisoformat(expires_at)
