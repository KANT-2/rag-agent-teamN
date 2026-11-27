
"""웹 화면 제공과 API 경로: 화면 주소, 정적 파일, 로그인 요구."""
import pytest
from fastapi.testclient import TestClient


def test_home_serves_the_web_app():
    from app.api.main import app

    client = TestClient(app)
    home = client.get("/")
    assert home.status_code == 200
    assert 'id="app-root"' in home.text and '/assets/react-app.js' in home.text
    assert client.get("/api/session").status_code == 200


@pytest.mark.parametrize("path", [
    "/home", "/records?id=example", "/compare?a=example&b=other", "/submission", "/jobs?job=example", "/settings",
])
def test_screen_urls_serve_the_app_on_direct_load_and_refresh(path):
    from app.api.main import app

    client = TestClient(app)
    for _ in range(2):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert 'id="app-root"' in response.text and '/assets/react-app.js' in response.text
        assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/unknown-screen", "/api/not-a-route", "/api/records/not/a/route",
                                  "/rag-work", "/experiments", "/pdf", "/traces"])
def test_frontend_routes_do_not_swallow_missing_api_or_unknown_paths(path):
    from app.api.main import app

    response = TestClient(app).get(path)
    assert response.status_code == 404 and "app-root" not in response.text


def test_api_only_host_does_not_serve_the_web_app():
    from app.api.main import create_app

    client = TestClient(create_app(serve_web=False))
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 307 and home.headers["location"] == "/docs"
    assert client.get("/assets/styles.css").status_code == 404
    assert client.get("/records").status_code == 404
    assert client.get("/settings").status_code == 404
    assert client.get("/docs").status_code == 200
    assert client.get("/api/session").status_code == 200


def test_web_assets_negotiate_gzip(monkeypatch, tmp_path):
    from app.api import main

    web = tmp_path / "web"
    web.mkdir()
    script = b"console.log('RAG Lab');\n" * 512
    (web / "react-app.js").write_bytes(script)
    monkeypatch.setattr(main, "ROOT", tmp_path)
    client = TestClient(main.create_app())
    compressed = client.get("/assets/react-app.js", headers={"Accept-Encoding": "gzip"})
    assert compressed.headers["content-encoding"] == "gzip"
    assert "Accept-Encoding" in compressed.headers["vary"]
    assert compressed.content == script
    plain = client.get("/assets/react-app.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers
    assert plain.content == script


def test_api_requires_the_google_session(monkeypatch):
    from app.accounts import AccountPolicy
    from app.api.auth import CALLBACK_PATH, GoogleAuth
    from app.api.main import app

    origin = "https://lab.example.test"
    settings = GoogleAuth("test-client", "test-secret", "s" * 48, origin + CALLBACK_PATH,
                          origin, AccountPolicy(True, frozenset({"member@example.test"}), frozenset()))
    monkeypatch.setattr(app.state, "google_auth", settings, raising=False)
    client = TestClient(app)
    for path in ("/api/jobs", "/api/records", "/api/submissions", "/api/team-members"):
        assert client.get(path).status_code == 401, path
    assert client.get("/api/session").status_code == 200
    assert client.get("/jobs/summary").status_code == 404  # API 는 /api 아래에만 있다
