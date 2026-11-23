"""개인 API 키: 로그인한 사람이 발급하고, 키(Authorization: Bearer rlab_…)로 /api 를 부른다.

지켜야 할 것:
- 키 발급·재발급·폐기는 로그인한 브라우저에서만 (같은 출처). API 키로는 키를 다룰 수 없다.
- 키로 들어온 요청은 발급한 사람의 요청이다 (owner·actor 가 그 계정).
- 키로는 조회(GET)와 질문(@api_key_writable 로 표시한 주소)만. 질문은 1시간 한도가 있다.
- 재발급·폐기·만료하면 예전 키는 바로 401. 틀린 키도 401. rlab_ 가 아닌 Bearer 는 키로 보지 않는다.
- DB 에는 키 원문이 남지 않는다. 허용 목록에서 빠진 계정의 키는 더 쓰지 못한다.
"""
from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from app.api.auth import SESSION_USER, GoogleAuth, configure_google, current_owner
from app.api.deps import actor, api_key_writable, browser_access
from app.api.routes import api_keys as api_key_routes
from app.schemas.models import utcnow
from app.storage import db

ORIGIN = "https://lab.example.test"
MEMBER = "member@example.test"


@pytest.fixture
def lab(lab_env):
    """Google 로그인을 켠 작은 앱. /test/login 이 로그인 세션을 만든다 (Google 왕복 없이)."""
    app = FastAPI()
    configure_google(app, GoogleAuth("client-id", "client-secret", "s" * 48, ORIGIN + "/api/auth/google/callback",
                                     ORIGIN, frozenset({MEMBER}), frozenset()))
    app.include_router(api_key_routes.router, prefix="/api", dependencies=[Depends(browser_access)])

    @app.get("/test/login")
    def test_login(request: Request):
        request.session[SESSION_USER] = {"sub": "google-account", "email": MEMBER, "email_verified": True}
        return {"ok": True}

    @app.api_route("/api/whoami", methods=["GET", "POST"], dependencies=[Depends(browser_access)])
    def whoami(request: Request):
        return {"owner": current_owner(request), "actor": actor(request, "typed-name")}

    @app.post("/api/ask", dependencies=[Depends(browser_access)])
    @api_key_writable
    def ask(request: Request):
        return {"owner": current_owner(request)}

    with TestClient(app, base_url=ORIGIN) as client:
        def login():
            client.get("/test/login")
            assert client.get("/api/whoami").status_code == 200

        def issue() -> str:
            login()
            key = client.post("/api/api-key", headers={"Origin": ORIGIN}).json()["key"]
            client.cookies.clear()  # 이제 로그인 없이 키만으로 부른다 (튜터님·스크립트)
            return key

        yield client, login, issue


def bearer(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


def test_issue_use_reissue_and_revoke(lab):
    client, login, _ = lab
    login()
    assert client.get("/api/api-key").json()["exists"] is False
    assert client.post("/api/api-key").status_code == 403  # 로그인 세션의 변경 요청은 같은 출처에서만
    issued = client.post("/api/api-key", headers={"Origin": ORIGIN})
    assert issued.status_code == 200 and issued.headers["cache-control"] == "no-store"
    key = issued.json()["key"]
    assert key.startswith("rlab_")
    shown = client.get("/api/api-key").json()
    assert shown["exists"] and shown["fingerprint"] == issued.json()["fingerprint"] and "key" not in shown
    assert shown["expires_at"] > shown["created_at"] and shown["expired"] is False

    client.cookies.clear()
    assert client.get("/api/whoami").status_code == 401
    me = client.get("/api/whoami", headers=bearer(key))
    assert me.status_code == 200 and me.json() == {"owner": MEMBER, "actor": MEMBER}
    wrong = client.get("/api/whoami", headers=bearer("rlab_wrong-key"))
    assert wrong.status_code == 401 and wrong.headers["www-authenticate"] == "Bearer"
    assert client.get("/api/whoami", headers={"Authorization": f"Basic {key}"}).status_code == 401

    # 키로는 키를 다룰 수 없다 (키가 새도 키를 바꾸거나 지울 수 없게)
    assert client.get("/api/api-key", headers=bearer(key)).status_code == 403
    assert client.post("/api/api-key", headers=bearer(key)).status_code == 403
    assert client.delete("/api/api-key", headers=bearer(key)).status_code == 403

    login()
    new_key = client.post("/api/api-key", headers={"Origin": ORIGIN}).json()["key"]
    client.cookies.clear()
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 401  # 재발급 → 예전 키 무효
    assert client.get("/api/whoami", headers=bearer(new_key)).status_code == 200

    login()
    assert client.delete("/api/api-key", headers={"Origin": ORIGIN}).status_code == 204
    client.cookies.clear()
    assert client.get("/api/whoami", headers=bearer(new_key)).status_code == 401  # 폐기 → 무효


def test_key_can_only_read_and_ask(lab):
    client, _, issue = lab
    key = issue()
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 200  # 조회는 된다
    denied = client.post("/api/whoami", headers=bearer(key))  # 표시하지 않은 쓰기 주소는 안 된다
    assert denied.status_code == 403 and "조회와 질문" in denied.json()["detail"]
    asked = client.post("/api/ask", headers=bearer(key))  # @api_key_writable 로 표시한 주소는 된다 (출처 검사 없음)
    assert asked.status_code == 200 and asked.json() == {"owner": MEMBER}


def test_query_limit_per_hour(lab, set_env):
    client, _, issue = lab
    set_env(RAG_API_KEY_QUERIES_PER_HOUR="2")
    key = issue()
    assert [client.post("/api/ask", headers=bearer(key)).status_code for _ in range(2)] == [200, 200]
    over = client.post("/api/ask", headers=bearer(key))
    assert over.status_code == 429 and 0 < int(over.headers["retry-after"]) <= 3600
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 200  # 조회는 세지 않는다
    earlier = (utcnow() - timedelta(hours=2)).isoformat()
    with db.transaction() as conn:  # 1시간이 지나면 다시 셀 수 있다
        conn.execute("UPDATE api_keys SET window_start=?", (earlier,))
    assert client.post("/api/ask", headers=bearer(key)).status_code == 200


def test_key_expires_and_records_last_use(lab):
    client, login, issue = lab
    key = issue()
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 200
    login()
    shown = client.get("/api/api-key").json()
    assert shown["last_used_at"] is not None  # 마지막 사용 시각이 남는다
    with db.transaction() as conn:
        conn.execute("UPDATE api_keys SET expires_at=?", ((utcnow() - timedelta(seconds=1)).isoformat(),))
    assert client.get("/api/api-key").json()["expired"] is True
    client.cookies.clear()
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 401  # 만료 → 무효


def test_other_bearer_uses_login_session(lab):
    # rlab_ 가 아닌 Bearer(프록시가 붙인 값 등)는 키로 보지 않고 로그인 세션을 본다.
    client, login, _ = lab
    login()
    me = client.get("/api/whoami", headers=bearer("proxy-token"))
    assert me.status_code == 200 and me.json()["owner"] == MEMBER
    client.cookies.clear()
    assert client.get("/api/whoami", headers=bearer("proxy-token")).status_code == 401  # 세션이 없으면 그대로 401


def test_database_keeps_only_a_hash(lab):
    client, _, issue = lab
    key = issue()
    rows = [dict(row) for row in db.get_conn().execute("SELECT * FROM api_keys")]
    assert len(rows) == 1 and rows[0]["owner"] == MEMBER
    assert all(key not in str(value) for value in rows[0].values())


def test_key_stops_when_account_is_no_longer_allowed(lab):
    client, _, issue = lab
    key = issue()
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 200
    app = client.app
    app.state.google_auth = dataclasses.replace(app.state.google_auth, allowed_emails=frozenset({"other@example.test"}))
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 401


def test_main_app_serves_api_key_routes(lab_env, set_env):
    # 실제 앱 조립(create_app)에도 키 주소가 붙고, 키로 조회(/runs)와 질문(/query)을 부를 수 있다. (로그인을 끈 로컬 실행)
    from app.api.main import create_app

    set_env(GOOGLE_OAUTH_ENABLED=None)
    with TestClient(create_app(serve_web=False)) as client:
        key = client.post("/api/api-key").json()["key"]
        assert client.get("/api/runs", headers=bearer(key)).status_code == 200
        assert client.get("/api/runs", headers=bearer("rlab_wrong")).status_code == 401
        assert client.get("/api/api-key", headers=bearer(key)).status_code == 403
        assert client.post("/api/query", headers=bearer(key), json={}).status_code == 422  # 키는 통과, 본문 검사에서 걸림
        assert client.post("/api/experiments", headers=bearer(key), json={}).status_code == 403  # 실험 만들기는 안 됨


def test_key_cannot_issue_mcp_credentials(lab_env, set_env):
    # API 키로 MCP 연결·승인 코드를 만들 수 없다 (키를 폐기해도 그 연결이 남는 것을 막는다).
    from app.api.main import create_app

    set_env(GOOGLE_OAUTH_ENABLED=None)
    with TestClient(create_app(serve_web=False)) as client:
        key = client.post("/api/api-key").json()["key"]
        assert client.post("/api/rag-work/mcp/connection", headers=bearer(key)).status_code == 403
        assert client.post("/api/rag-work/w1/mcp-snapshots/s1/approval", headers=bearer(key)).status_code == 403
        assert client.post("/api/rag-work/mcp/connection").status_code == 200  # 브라우저(키 없이)는 그대로 된다
        assert client.get("/api/rag-work/mcp/snapshots", headers=bearer(key)).status_code == 200  # 읽기는 키로도 된다
