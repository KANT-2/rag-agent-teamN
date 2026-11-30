"""Anonymous readers can inspect published records. Operations require an account."""
import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.records import store


@pytest.mark.parametrize("prefix", ["records", "replays"])
def test_public_record_reading_without_oauth(monkeypatch, lab_env, prefix):
    monkeypatch.setenv("RAG_PUBLIC_RECORDS", "1")
    monkeypatch.delenv("GOOGLE_OAUTH_ENABLED", raising=False)
    monkeypatch.setattr(store, "summary", lambda: {"published": 3})
    with TestClient(create_app(serve_web=False)) as client:
        session = client.get("/api/session").json()
        assert session["public_records"] and not session["authentication_required"]
        assert "profile" not in session
        assert client.get(f"/api/{prefix}/summary").json() == {"published": 3}
        assert client.get(f"/api/{prefix}/runs/private-job").status_code == 401
        assert client.get(f"/api/{prefix}/sync").status_code == 401
        assert client.post(f"/api/{prefix}/sync").status_code == 401
        assert client.post(f"/api/{prefix}/x/reproduce").status_code == 401
        assert client.delete(f"/api/{prefix}/x/pin").status_code == 401
        assert client.get("/api/submissions").status_code == 401
        assert client.post("/api/submissions/runner-bearer").status_code == 401
        assert client.get("/api/personal-openai-key").status_code == 401

