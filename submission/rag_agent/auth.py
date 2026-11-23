"""Team Agent API 키(Bearer) 검사 — Portal 공지 621 "인증" 절.

이 키는 OpenAI 키와 다르다. 튜터님(Portal Runner)이 우리 /agent/invoke 를 부를 때 내미는 출입증이다.

- 키 파일이 없으면 검사하지 않는다 → Portal "인증 없음"(기본값) 과 같은 동작, 지금까지와 똑같다.
- 키 파일에는 키 원문이 아니라 SHA-256 해시만 둔다. 원문은 발급할 때 화면에 한 번만 나온다.
- /health 는 검사하지 않는다 (규격). /agent/invoke 만 검사한다.
- 요청마다 파일을 다시 읽으므로 재발급(rotate)해도 서버를 다시 켤 필요가 없다. (작은 파일이라 1ms 도 안 걸림)
- 파일이 있는데 깨졌으면 "막는" 쪽으로 처리한다. 상태는 /health 의 "auth" 와 scripts/agent_key.py status 로 본다.

발급·재발급·끄기: python scripts/agent_key.py issue | rotate | status | off
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import AGENT_KEY_FILE

KST = timezone(timedelta(hours=9))
KEY_PREFIX = "rla_"  # 다른 키(OpenAI sk-…)와 헷갈리지 않게 붙이는 머리글자

# 테스트에서 바꿔 끼울 수 있게 모듈 변수로 둔다.
KEY_FILE: Path = AGENT_KEY_FILE


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def load_state() -> tuple[str, dict | None]:
    """("off", None) 파일 없음 · ("on", 기록) 정상 · ("broken", None) 파일이 있지만 읽을 수 없음."""
    path = KEY_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return "off", None
    except OSError:
        return "broken", None
    try:
        record = json.loads(text)
    except ValueError:
        return "broken", None
    digest = record.get("sha256") if isinstance(record, dict) else None
    if not isinstance(digest, str) or len(digest) != 64:
        return "broken", None
    return "on", record


def mode() -> str:
    """/health 에 보여 줄 인증 상태: none(인증 없음) / bearer / broken(키 파일 오류 — 모든 호출이 막힘)."""
    state, _ = load_state()
    return {"off": "none", "on": "bearer"}.get(state, "broken")


def is_authorized(authorization: str | None) -> bool:
    """Authorization 헤더가 지금 키와 맞는지. 키를 켜지 않았으면 항상 True."""
    state, record = load_state()
    if state == "off":
        return True
    if state != "on" or not authorization:
        return False
    scheme, _, token = authorization.strip().partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return False
    return hmac.compare_digest(_digest(token), record["sha256"])


def issue() -> tuple[str, dict]:
    """새 키를 만들어 해시만 저장하고 (키 원문, 저장한 기록) 을 돌려준다. 있던 키는 바로 무효가 된다."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    digest = _digest(key)
    record = {
        "sha256": digest,
        "fingerprint": digest[:8],  # 키 원문을 드러내지 않고 "어느 키인지" 구별하는 표시
        "created_at": datetime.now(KST).isoformat(timespec="seconds"),
    }
    path = KEY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)  # 반쯤 쓴 파일을 서버가 읽지 않게 한 번에 바꾼다
    return key, record


def remove() -> bool:
    """키 파일을 지워 "인증 없음" 으로 되돌린다. 지운 게 있으면 True."""
    try:
        KEY_FILE.unlink()
        return True
    except FileNotFoundError:
        return False
