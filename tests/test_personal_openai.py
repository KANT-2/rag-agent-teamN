"""The saved work credential is bound to a Google subject and never returned."""

from sqlalchemy import func, select
from app.storage.models import PersonalOpenAIKey
from fastapi import Request
from fastapi.testclient import TestClient

from app.api.auth import SESSION_USER
from app.api.main import create_app
from app.api.routes import pipeline
from app.storage import db

ORIGIN = "https://lab.example.test"
KEY_PATH = "/api/personal-openai-key"
USE_SAVED = {"X-Use-Saved-OpenAI-Key": "1"}


def test_persistent_key_storage_requires_google_login(lab_env, set_env):
    set_env(GOOGLE_OAUTH_ENABLED="0")
    with TestClient(create_app(serve_web=False)) as client:
        assert client.put(KEY_PATH, json={"key": "sk-test-local"}).status_code == 401
        assert client.delete(KEY_PATH).status_code == 401
    assert db.scalar(select(func.count()).select_from(PersonalOpenAIKey)) == 0


def test_personal_openai_key_is_encrypted_and_available_in_a_new_session(lab_env, set_env, monkeypatch):
    set_env(GOOGLE_OAUTH_ENABLED="1", GOOGLE_OAUTH_CLIENT_ID="test", GOOGLE_OAUTH_CLIENT_SECRET="test",
            GOOGLE_OAUTH_SESSION_SECRET="s" * 48, GOOGLE_OAUTH_ALLOWED_EMAILS="a@example.test,b@example.test",
            GOOGLE_OAUTH_REDIRECT_URI=ORIGIN + "/api/auth/google/callback")
    used_keys = []

    def model_catalog(*, openai_api_key):
        used_keys.append(openai_api_key)
        return {"status": "ok"}

    monkeypatch.setattr(pipeline, "openai_model_catalog", model_catalog)

    def browser():
        app = create_app(serve_web=False)

        @app.get("/test/login/{account}")
        def login(account: str, request: Request):
            request.session[SESSION_USER] = {
                "sub": f"google-{account}", "email": f"{account}@example.test", "email_verified": True,
            }
            return {"ok": True}

        return TestClient(app, base_url=ORIGIN)

    origin = {"Origin": ORIGIN}
    key = "sk-test-personal-a"
    with browser() as first:
        assert first.put(KEY_PATH, headers=origin, json={"key": key}).status_code == 401
        assert first.get("/test/login/a").is_success
        assert first.put(KEY_PATH, json={"key": key}).status_code == 403
        invalid = first.put(KEY_PATH, headers=origin, json={"key": "invalid private key"})
        assert invalid.status_code == 422 and "invalid private key" not in invalid.text
        saved = first.put(KEY_PATH, headers=origin, json={"key": key})
        assert saved.is_success and saved.json() == {"configured": True}
        assert saved.headers["Cache-Control"] == "no-store" and key not in str(saved.headers)
        row = db.row(select(PersonalOpenAIKey.subject, PersonalOpenAIKey.credential))
        assert row["subject"] == "google-a" and key not in row["credential"]
        sql_path = lab_env / "artifacts" / "lab.sqlite3"
        assert key.encode() not in sql_path.read_bytes()
        for wal in sql_path.parent.glob("lab.sqlite3-wal"):
            assert key.encode() not in wal.read_bytes()
        personal_bearer = first.post("/api/api-key", headers=origin).json()["key"]

    with browser() as reopened, browser() as other:
        assert reopened.get("/test/login/a").is_success
        info = reopened.get("/api/session")
        assert info.json()["personal_openai"] is True and key not in info.text
        assert reopened.get("/api/llm/models", headers=USE_SAVED).is_success
        assert used_keys[-1] == key
        assert reopened.get("/api/llm/models", headers={**USE_SAVED, "X-OpenAI-Api-Key": "explicit-key"}).is_success
        assert used_keys[-1] == "explicit-key"
        assert reopened.get("/api/llm/models").is_success
        assert used_keys[-1] is None

        work = reopened.post("/api/rag-work", headers=origin, json={"source_file": "sample_manual.pdf"}).json()
        assert other.get("/test/login/b").is_success
        viewed = other.get(f"/api/rag-work/{work['work_id']}")
        assert viewed.is_success and viewed.json()["can_edit"] is False
        assert other.get(KEY_PATH, params={"subject": "google-a"}).status_code == 405
        assert other.get("/api/session").json()["personal_openai"] is False
        assert other.get("/api/llm/models", headers=USE_SAVED).is_success
        assert used_keys[-1] is None
        assert other.put(KEY_PATH, headers=origin, json={"key": "sk-test-personal-b"}).is_success
        assert other.get("/api/llm/models", headers=USE_SAVED).is_success
        assert used_keys[-1] == "sk-test-personal-b"
        assert reopened.get("/api/llm/models", headers=USE_SAVED).is_success
        assert used_keys[-1] == key

        bearer = {**USE_SAVED, "Authorization": f"Bearer {personal_bearer}"}
        assert reopened.get("/api/llm/models", headers=bearer).is_success
        assert used_keys[-1] is None
        assert reopened.delete(KEY_PATH, headers=bearer).status_code == 403
        assert reopened.delete(KEY_PATH, headers=origin).status_code == 204
        assert reopened.get("/api/session").json()["personal_openai"] is False
        assert reopened.get("/api/llm/models", headers=USE_SAVED).is_success
        assert used_keys[-1] is None
        assert other.get("/api/session").json()["personal_openai"] is True
