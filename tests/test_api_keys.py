"""개인 API 키: 로그인한 사람이 발급하고, 키(Authorization: Bearer)로 /api 를 부른다.

지켜야 할 것:
- 키 발급·재발급·폐기는 로그인한 브라우저에서만 (같은 출처). API 키로는 키를 다룰 수 없다.
- 키로 들어온 요청은 발급한 사람의 요청이다 (owner·actor 가 그 계정).
- 재발급·폐기하면 예전 키는 바로 401. 틀린 키도 401.
- DB 에는 키 원문이 남지 않는다. 허용 목록에서 빠진 계정의 키는 더 쓰지 못한다.
"""
from __future__ import annotations

import dataclasses

import pytest
from fastapi import Depends, Request

from app.api.auth import CALLBACK_PATH, current_owner
from app.api.deps import actor, browser_access
from app.api.routes import api_keys as api_key_routes
from app.storage import db
from test_google_auth import ALLOWED, ORIGIN, oauth_client, start_login  # noqa: F401  (fixture 재사용)


@pytest.fixture
def lab(oauth_client, lab_env):  # noqa: F811
    client, claims, calls = oauth_client
    app = client.app
    app.include_router(api_key_routes.router, prefix="/api", dependencies=[Depends(browser_access)])

    @app.api_route("/api/whoami", methods=["GET", "POST"], dependencies=[Depends(browser_access)])
    def whoami(request: Request):
        return {"owner": current_owner(request), "actor": actor(request, "typed-name")}

    def login():
        args = start_login(client)
        claims["nonce"] = args["nonce"]
        client.get(CALLBACK_PATH, params={"state": args["state"], "code": "test-code"})
        assert client.get("/api/whoami").status_code == 200

    return client, login


def bearer(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


def test_issue_use_reissue_and_revoke(lab):
    client, login = lab
    login()
    assert client.get("/api/api-key").json() == {"exists": False}
    assert client.post("/api/api-key").status_code == 403  # 로그인 세션의 변경 요청은 같은 출처에서만
    issued = client.post("/api/api-key", headers={"Origin": ORIGIN})
    assert issued.status_code == 200 and issued.headers["cache-control"] == "no-store"
    key = issued.json()["key"]
    assert key.startswith("rlab_")
    shown = client.get("/api/api-key").json()
    assert shown["exists"] and shown["fingerprint"] == issued.json()["fingerprint"] and "key" not in shown

    client.cookies.clear()  # 이제 로그인 없이 키만으로 부른다 (튜터님·스크립트)
    assert client.get("/api/whoami").status_code == 401
    me = client.get("/api/whoami", headers=bearer(key))
    assert me.status_code == 200 and me.json() == {"owner": ALLOWED, "actor": ALLOWED}
    assert client.post("/api/whoami", headers=bearer(key)).status_code == 200  # 쿠키를 안 쓰니 출처 검사 없음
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


def test_database_keeps_only_a_hash(lab):
    client, login = lab
    login()
    key = client.post("/api/api-key", headers={"Origin": ORIGIN}).json()["key"]
    rows = [dict(row) for row in db.get_conn().execute("SELECT * FROM api_keys")]
    assert len(rows) == 1 and rows[0]["owner"] == ALLOWED
    assert all(key not in str(value) for value in rows[0].values())


def test_main_app_serves_api_key_routes(lab_env, set_env):
    # 실제 앱 조립(create_app)에도 키 주소가 붙고, 키로 다른 /api 주소(/runs)를 부를 수 있다. (로그인을 끈 로컬 실행)
    from fastapi.testclient import TestClient

    from app.api.main import create_app

    set_env(GOOGLE_OAUTH_ENABLED=None)
    with TestClient(create_app(serve_web=False)) as client:
        key = client.post("/api/api-key").json()["key"]
        assert client.get("/api/runs", headers=bearer(key)).status_code == 200
        assert client.get("/api/runs", headers=bearer("rlab_wrong")).status_code == 401
        assert client.get("/api/api-key", headers=bearer(key)).status_code == 403


def test_key_cannot_issue_mcp_credentials(lab_env, set_env):
    # API 키로 MCP 연결·승인 코드를 만들 수 없다 (키를 폐기해도 그 연결이 남는 것을 막는다).
    from fastapi.testclient import TestClient

    from app.api.main import create_app

    set_env(GOOGLE_OAUTH_ENABLED=None)
    with TestClient(create_app(serve_web=False)) as client:
        key = client.post("/api/api-key").json()["key"]
        assert client.post("/api/rag-work/mcp/connection", headers=bearer(key)).status_code == 403
        assert client.post("/api/rag-work/w1/mcp-snapshots/s1/approval", headers=bearer(key)).status_code == 403
        assert client.post("/api/rag-work/mcp/connection").status_code == 200  # 브라우저(키 없이)는 그대로 된다
        assert client.get("/api/rag-work/mcp/snapshots", headers=bearer(key)).status_code == 200  # 읽기는 키로도 된다


def test_key_stops_when_account_is_no_longer_allowed(lab):
    client, login = lab
    login()
    key = client.post("/api/api-key", headers={"Origin": ORIGIN}).json()["key"]
    client.cookies.clear()
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 200
    app = client.app
    app.state.google_auth = dataclasses.replace(app.state.google_auth, allowed_emails=frozenset({"other@example.test"}))
    assert client.get("/api/whoami", headers=bearer(key)).status_code == 401
