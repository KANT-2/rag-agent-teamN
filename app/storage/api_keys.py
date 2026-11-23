"""개인 API 키: 로그인한 사람이 발급받아 스크립트나 다른 사람(튜터님 등)이 API 를 부를 때 쓴다.

    Authorization: Bearer <키>

- 한 사람(owner)당 키 하나. 다시 발급하면 예전 키는 그 자리에서 무효가 된다.
- DB 에는 키 원문이 아니라 SHA-256 해시만 둔다. 원문은 발급 응답에 한 번만 나온다.
- 키로 들어온 요청은 키를 발급한 사람(owner)의 요청으로 처리한다 (같은 권한·같은 기록).
"""
from __future__ import annotations

import hashlib
import secrets

from app.schemas.models import utcnow
from app.storage import db

PREFIX = "rlab_"  # OpenAI 키(sk-…)와 헷갈리지 않게 붙이는 머리글자


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def issue(owner: str, hosted_domain: str | None = None) -> dict:
    """새 키를 만들고 예전 키를 지운다. 응답의 key 는 다시 볼 수 없다."""
    key = PREFIX + secrets.token_urlsafe(32)
    digest = _digest(key)
    record = {"fingerprint": digest[:8], "created_at": utcnow().isoformat()}
    with db.transaction() as conn:
        conn.execute("DELETE FROM api_keys WHERE owner=?", (owner,))
        conn.execute(
            "INSERT INTO api_keys (owner, digest, fingerprint, hosted_domain, created_at) VALUES (?, ?, ?, ?, ?)",
            (owner, digest, record["fingerprint"], hosted_domain, record["created_at"]),
        )
    return {"key": key, **record}


def info(owner: str) -> dict:
    """지금 키가 있는지와 구별 표시·발급 시각 (키 원문은 돌려주지 않는다)."""
    row = db.get_conn().execute("SELECT fingerprint, created_at FROM api_keys WHERE owner=?", (owner,)).fetchone()
    return {"exists": True, "fingerprint": row["fingerprint"], "created_at": row["created_at"]} if row else {"exists": False}


def revoke(owner: str) -> bool:
    with db.transaction() as conn:
        return conn.execute("DELETE FROM api_keys WHERE owner=?", (owner,)).rowcount > 0


def lookup(key: str) -> dict | None:
    """키가 맞으면 {"owner", "hosted_domain"}, 아니면 None."""
    if not key.startswith(PREFIX) or len(key) > 200:
        return None
    row = db.get_conn().execute("SELECT owner, hosted_domain FROM api_keys WHERE digest=?", (_digest(key),)).fetchone()
    return {"owner": row["owner"], "hosted_domain": row["hosted_domain"]} if row else None
