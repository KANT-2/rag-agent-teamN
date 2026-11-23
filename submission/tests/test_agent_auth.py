"""Team Agent API 키(Bearer) 검사 시험. LLM·색인 없이 /agent/invoke 함수를 직접 부른다.

지켜야 할 것 (Portal 공지 621 인증 절):
- 키 파일이 없으면 지금처럼 누구나 부를 수 있다 ("인증 없음").
- 키를 켜면 Authorization: Bearer <키> 가 맞을 때만 답한다. /health 는 검사하지 않는다.
- 재발급하면 서버를 다시 켜지 않아도 옛 키는 바로 막히고 새 키가 통한다.
- 키 파일에는 키 원문이 남지 않는다.
"""

import asyncio
import json

import pytest
from starlette.requests import Request

from rag_agent import auth, main


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    # 실제 서버의 키 파일·로그를 건드리지 않는다.
    monkeypatch.setattr(auth, "KEY_FILE", tmp_path / "secrets" / "agent_api_key.json")
    logs: list[dict] = []
    monkeypatch.setattr(main, "_write_log", logs.append)
    monkeypatch.setattr(
        main,
        "answer_question",
        lambda question: {"answer": f"답: {question}", "evidence": [], "abstained": False, "usage": {}, "meta": {}},
    )
    return logs


def call(authorization: str | None = None, question: str = "DCP-T830DW는 어떤 프린터인가요?"):
    body = json.dumps({"question": question}).encode("utf-8")
    headers = [(b"content-type", b"application/json")]
    if authorization is not None:
        headers.append((b"authorization", authorization.encode("utf-8")))
    scope = {"type": "http", "method": "POST", "path": "/agent/invoke", "headers": headers, "query_string": b""}
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    response = asyncio.run(main.invoke(Request(scope, receive)))
    return response.status_code, json.loads(response.body)


def test_no_key_file_means_no_auth():
    status, body = call()
    assert status == 200
    assert body["answer"].startswith("답:")
    assert main.health()["auth"] == "none"


def test_key_required_after_issue(isolated):
    key, _ = auth.issue()
    assert key.startswith(auth.KEY_PREFIX)
    assert main.health()["auth"] == "bearer"

    assert call()[0] == 401  # 헤더 없음
    assert call("Bearer wrong-key")[0] == 401  # 틀린 키
    assert call(f"Basic {key}")[0] == 401  # Bearer 가 아님
    assert call("Bearer ")[0] == 401  # 빈 키

    status, body = call(f"Bearer {key}")
    assert status == 200 and body["answer"].startswith("답:")
    assert call(f"bearer {key}")[0] == 200  # 방식 이름은 대소문자 무관
    assert call(f"  Bearer   {key}  ")[0] == 200  # 앞뒤 공백 허용

    # 거절된 호출은 로그에 상태만 남고 키는 남지 않는다
    rejected = [r for r in isolated if r.get("status") == "unauthorized"]
    assert rejected and all(key not in json.dumps(r) for r in rejected)


def test_health_never_requires_key():
    auth.issue()
    assert main.health()["status"] == "ok"


def test_rotate_blocks_old_key_without_restart():
    old, first = auth.issue()
    new, second = auth.issue()
    assert old != new and first["fingerprint"] != second["fingerprint"]
    assert call(f"Bearer {old}")[0] == 401
    assert call(f"Bearer {new}")[0] == 200


def test_key_file_has_hash_not_plaintext():
    key, record = auth.issue()
    text = auth.KEY_FILE.read_text(encoding="utf-8")
    assert key not in text
    assert json.loads(text)["sha256"] == record["sha256"]


def test_broken_key_file_blocks_calls():
    auth.KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    auth.KEY_FILE.write_text("not json", encoding="utf-8")
    assert main.health()["auth"] == "broken"
    assert call("Bearer anything")[0] == 401


def test_off_returns_to_no_auth():
    key, _ = auth.issue()
    assert auth.remove() is True
    assert auth.remove() is False
    assert call()[0] == 200
    assert main.health()["auth"] == "none"
