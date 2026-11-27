
from sqlalchemy import select
from app.storage.models import RunnerAuth
import os
import subprocess
import sys

from fastapi import Request
from fastapi.testclient import TestClient

KEY_PATH = "/api/submissions/grading-key"
RUNNER_PATH = "/api/submissions/runner-bearer"


def test_grading_key_survives_restart_and_is_locked(lab_env, set_env, monkeypatch):
    from app.api.main import create_app
    from app.config import get_settings
    from app.submission import grading_key, selection

    set_env(RAG_GRADING_OPENAI_API_KEY="", OPENAI_API_KEY="lab-fake-key", GOOGLE_OAUTH_ENABLED="0")
    client = TestClient(create_app(serve_web=False))
    assert client.get(KEY_PATH).json() == {"configured": False}
    invalid = client.put(KEY_PATH, json={"key": "INVALID TEST SECRET"})
    assert invalid.status_code == 422
    assert "INVALID TEST SECRET" not in invalid.text
    assert client.put(KEY_PATH, content='{"key":"attempt"}').status_code == 415
    assert client.put(KEY_PATH, json={"key": "a" * 4097}).status_code == 413

    set_env(RAG_GRADING_OPENAI_API_KEY="provisioned-test-key")
    assert grading_key.grading_openai_key() == "provisioned-test-key"
    success = client.put(KEY_PATH, json={"key": "grading-test-key"})
    assert success.is_success and success.json() == {"configured": True}
    assert grading_key.grading_openai_key() == "grading-test-key"
    assert get_settings().openai_api_key == "lab-fake-key"
    assert "grading-test-key" not in client.get(KEY_PATH).text
    db_path = lab_env / "artifacts" / "lab.sqlite3"
    stored_key = db_path.with_name(".lab.sqlite3.grading-openai-key")
    assert b"grading-test-key" not in db_path.read_bytes()
    assert b"grading-test-key" not in stored_key.read_bytes()
    if os.name == "posix":
        assert stored_key.stat().st_mode & 0o077 == 0

    clean_env = os.environ.copy()
    del clean_env["RAG_GRADING_OPENAI_API_KEY"]
    subprocess.run([sys.executable, "-c", """
from fastapi.testclient import TestClient
from app.api.main import create_app
from app.submission.grading_key import grading_openai_key

client = TestClient(create_app(serve_web=False))
assert client.get('/api/submissions/grading-key').json() == {'configured': True}
assert grading_openai_key() == 'grading-test-key'
"""], env=clean_env, check=True, timeout=20)

    monkeypatch.setattr(selection, "active_submission", lambda: {"submission_id": "sub-active"})
    response = client.put(KEY_PATH, json={"key": "replacement-test-key"})
    assert response.status_code == 409 and "replacement-test-key" not in response.text
    assert grading_key.grading_openai_key() == "grading-test-key"


def test_grading_key_requires_the_browser_session_when_login_is_enabled(lab_env, set_env):
    from app.api.auth import SESSION_USER
    from app.api.main import create_app

    origin = "https://lab.example.test"
    set_env(RAG_GRADING_OPENAI_API_KEY="", GOOGLE_OAUTH_ENABLED="1", GOOGLE_OAUTH_CLIENT_ID="testing",
            GOOGLE_OAUTH_CLIENT_SECRET="testing", GOOGLE_OAUTH_SESSION_SECRET="s" * 48,
            GOOGLE_OAUTH_ALLOWED_EMAILS="user@example.test",
            GOOGLE_OAUTH_REDIRECT_URI=origin + "/api/auth/google/callback")
    app = create_app(serve_web=False)

    @app.get("/test/login")
    def login(request: Request):
        request.session[SESSION_USER] = {"sub": "google-1", "email": "user@example.test", "email_verified": True}
        return {"ok": True}

    client = TestClient(app, base_url=origin)
    body = {"key": "test-grading-key"}
    assert client.get("/health").json() == {"status": "ok"}
    assert client.put(KEY_PATH, json=body).status_code == 401
    assert client.post(RUNNER_PATH).status_code == 401
    assert client.get("/test/login").is_success
    assert client.put(KEY_PATH, json=body, headers={"Origin": "https://another.example.test"}).status_code == 403
    assert client.post(RUNNER_PATH, headers={"Origin": "https://another.example.test"}).status_code == 403
    assert client.get(KEY_PATH).json() == {"configured": False}
    assert client.put(KEY_PATH, json=body, headers={"Origin": origin}).json() == {"configured": True}
    assert client.post(RUNNER_PATH, headers={"Origin": origin}).is_success

    personal_key = client.post("/api/api-key", headers={"Origin": origin}).json()["key"]
    client.cookies.clear()
    bearer = {"Authorization": f"Bearer {personal_key}"}
    assert client.get(KEY_PATH, headers=bearer).status_code == 403
    assert client.put(KEY_PATH, headers=bearer, json=body).status_code == 403
    assert client.get(RUNNER_PATH, headers=bearer).status_code == 403
    assert client.post(RUNNER_PATH, headers=bearer).status_code == 403


def test_team_runner_bearer_lifecycle(lab_env, set_env, monkeypatch):
    from app.api.main import create_app
    from app.storage import db
    from app.submission import selection

    set_env(GOOGLE_OAUTH_ENABLED="0", RAG_RUNNER_BEARER_TOKEN="environment-test-token")
    client = TestClient(create_app(serve_web=False))

    def invoke(browser, token=None):
        # An empty body reaches validation after authentication, without calling a model.
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return browser.post("/agent/invoke", json={}, headers=headers)

    assert client.get(RUNNER_PATH).json() == {"configured": True, "issued_at": None}
    assert invoke(client, "environment-test-token").status_code == 400
    issued = client.post(RUNNER_PATH)
    assert issued.is_success and issued.headers["Cache-Control"] == "no-store"
    token = issued.json()["token"]
    assert token.startswith("rrun_") and not token.startswith("rlab_")
    assert "token" not in client.get(RUNNER_PATH).json()
    stored = db.row(select(RunnerAuth))
    assert token not in str(stored)

    # A fresh app with the same SQLite storage accepts the team token.
    restarted = TestClient(create_app(serve_web=False))
    assert restarted.get("/health").json() == {"status": "ok"}
    assert invoke(restarted, token).status_code == 400
    assert invoke(restarted, "environment-test-token").status_code == 401
    unauthorized = invoke(restarted)
    assert unauthorized.status_code == 401 and unauthorized.headers["WWW-Authenticate"] == "Bearer"

    with monkeypatch.context() as patch:
        patch.setattr(selection, "active_submission", lambda: {"submission_id": "active"})
        assert client.post(RUNNER_PATH).status_code == 409
        assert client.delete(RUNNER_PATH).status_code == 409
        assert invoke(client, token).status_code == 400

    replacement = client.post(RUNNER_PATH).json()["token"]
    assert invoke(restarted, token).status_code == 401
    assert invoke(restarted, replacement).status_code == 400
    assert client.delete(RUNNER_PATH).status_code == 204
    assert restarted.get(RUNNER_PATH).json() == {"configured": False, "issued_at": None}
    assert invoke(restarted).status_code == 400
