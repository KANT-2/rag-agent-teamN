"""Personal provider keys stay account-bound, encrypted, and separate from lab/submission auth."""
import dataclasses

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.accounts import AccountPolicy
from app.api.auth import SESSION_USER, GoogleAuth, configure_google
from app.api.deps import OpenAIKey, browser_access
from app.api.routes import personal_openai as routes, session
from app.storage import credentials, db, personal_openai
from app.storage.models import PersonalOpenAIKey, RunnerAuth

ORIGIN = "https://lab.example.test"
PATH = "/api/personal-openai-key"
ALICE_KEY = "sk-test-alice-private-provider-key"
BOB_KEY = "sk-test-bob-private-provider-key"
SUBJECTS = {"alice": "google-sub-alice", "bob": "google-sub-bob"}


@pytest.fixture
def account_client(lab_env, monkeypatch):
    app = FastAPI()
    configure_google(app, GoogleAuth("client", "secret", "s" * 48, ORIGIN + "/api/auth/google/callback",
        ORIGIN, AccountPolicy(True, frozenset({"alice@example.test", "bob@example.test"}), frozenset())))
    app.include_router(routes.router, prefix="/api")
    app.include_router(session.router, prefix="/api")

    @app.get("/test/login/{name}")
    def login(name: str, request: Request):
        request.session[SESSION_USER] = {"sub": SUBJECTS[name], "email": name + "@example.test",
                                       "email_verified": True}

    @app.get("/test/login-without-sub")
    def login_without_sub(request: Request):
        request.session[SESSION_USER] = {"email": "bob@example.test", "email_verified": True}

    @app.get("/test/selected-key", dependencies=[Depends(browser_access)])
    def selected_key(key: OpenAIKey):
        # Verify selection without adding a plaintext-returning endpoint even to this test app.
        return {"selected": "alice" if key == ALICE_KEY else "bob" if key == BOB_KEY else
                "explicit" if key == "sk-test-explicit" else "none"}

    def no_provider_calls(*args, **kwargs):
        pytest.fail("Saving or selecting a key must not contact the provider")

    monkeypatch.setattr("app.core.http.post_with_retry", no_provider_calls)
    with TestClient(app, base_url=ORIGIN) as client:
        yield app, client


def test_login_origin_and_retired_bearer_cannot_manage_provider_keys(account_client):
    _, client = account_client
    for method in ("GET", "PUT", "DELETE"):
        response = client.request(method, PATH, json={"key": ALICE_KEY}, headers={"Origin": ORIGIN})
        assert response.status_code == 401
        assert response.headers["cache-control"] == "no-store"
        assert ALICE_KEY not in response.text
    client.get("/test/login/alice")
    for method in ("PUT", "DELETE"):
        for origin in (None, "https://untrusted.example"):
            response = client.request(method, PATH, json={"key": ALICE_KEY},
                                      headers={"Origin": origin} if origin else {})
            assert response.status_code == 403
            assert response.headers["cache-control"] == "no-store"
    for method in ("GET", "PUT", "DELETE"):
        response = client.request(method, PATH, json={"key": ALICE_KEY},
            headers={"Origin": ORIGIN, "Authorization": "Bearer rlab_retired"})
        assert response.status_code == 401
    assert not personal_openai.configured(SUBJECTS["alice"])


def test_save_replace_delete_are_only_for_signed_in_subject(account_client, caplog):
    _, client = account_client
    client.get("/test/login/alice")
    assert client.get(PATH).json() == {"configured": False}
    response = client.put(PATH, json={"key": ALICE_KEY, "subject": SUBJECTS["bob"]}, headers={"Origin": ORIGIN})
    assert response.json() == {"configured": True}
    assert response.headers["cache-control"] == "no-store"
    assert ALICE_KEY not in response.text
    assert client.get("/api/session").json()["personal_openai"] is True
    assert personal_openai.read(SUBJECTS["alice"]) == ALICE_KEY
    assert not personal_openai.configured(SUBJECTS["bob"])
    encrypted = db.scalar(select(PersonalOpenAIKey.credential))
    assert ALICE_KEY not in encrypted and SUBJECTS["alice"] not in encrypted
    assert credentials.unseal(encrypted) == SUBJECTS["alice"] + "\0" + ALICE_KEY

    client.get("/test/login/bob")
    assert client.get(PATH).json() == {"configured": False}
    assert client.get("/api/session").json()["personal_openai"] is False
    assert client.put(PATH, json={"key": BOB_KEY}, headers={"Origin": ORIGIN}).json() == {"configured": True}
    client.get("/test/login/alice")
    new_key = "sk-test-alice-replacement"
    assert client.put(PATH, json={"key": new_key}, headers={"Origin": ORIGIN}).json() == {"configured": True}
    assert personal_openai.read(SUBJECTS["alice"]) == new_key
    assert personal_openai.read(SUBJECTS["bob"]) == BOB_KEY
    for _ in range(2):
        response = client.delete(PATH, headers={"Origin": ORIGIN})
        assert response.status_code == 204 and response.content == b""
        assert response.headers["cache-control"] == "no-store"
    assert client.get(PATH).json() == {"configured": False}
    assert client.get("/api/session").json()["personal_openai"] is False
    assert personal_openai.read(SUBJECTS["bob"]) == BOB_KEY
    for key in (ALICE_KEY, BOB_KEY, new_key):
        assert key not in caplog.text


def test_legacy_ciphertext_and_explicit_saved_key_selection(account_client):
    _, client = account_client
    # Same format as the three existing accounts; no migration or re-encryption required.
    db.add(PersonalOpenAIKey(subject=SUBJECTS["alice"],
        credential=credentials.seal(SUBJECTS["alice"] + "\0" + ALICE_KEY)))
    client.get("/test/login/alice")
    assert client.get(PATH).json() == {"configured": True}
    assert client.get("/test/selected-key").json() == {"selected": "none"}
    assert client.get("/test/selected-key", headers={"X-Use-Saved-OpenAI-Key": "1"}).json() == {"selected": "alice"}
    assert client.get("/test/selected-key", headers={"X-Use-Saved-OpenAI-Key": "1",
        "X-OpenAI-API-Key": "sk-test-explicit"}).json() == {"selected": "explicit"}
    client.get("/test/login/bob")
    assert client.get("/test/selected-key", headers={"X-Use-Saved-OpenAI-Key": "1"}).status_code == 422
    # Moving ciphertext to another account does not transfer ownership of its provider key.
    db.add(PersonalOpenAIKey(subject=SUBJECTS["bob"],
        credential=db.scalar(select(PersonalOpenAIKey.credential).where(PersonalOpenAIKey.subject == SUBJECTS["alice"]))))
    response = client.get("/test/selected-key", headers={"X-Use-Saved-OpenAI-Key": "1"})
    assert response.status_code == 422
    assert ALICE_KEY not in response.text and SUBJECTS["alice"] not in response.text


@pytest.mark.parametrize("payload,status", [
    ({"key": ""}, 422), ({"key": "sk-private with-space"}, 422), ({"key": "비밀"}, 422),
    ({"key": "x" * 513}, 422), ({"key": 123}, 422), ({"key": "line\nbreak"}, 422),
    ({"key": "x" * 4096}, 413), ({"subject": "someone-else"}, 422),
])
def test_invalid_body_is_bounded_and_never_echoed(account_client, payload, status):
    _, client = account_client
    client.get("/test/login/alice")
    response = client.put(PATH, json=payload, headers={"Origin": ORIGIN})
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert set(response.json()) == {"detail"}
    assert not personal_openai.configured(SUBJECTS["alice"])
    assert "sk-private" not in response.text and "someone-else" not in response.text


def test_malformed_media_and_crypto_failure_preserve_prior_key(account_client, monkeypatch):
    _, client = account_client
    client.get("/test/login/alice")
    personal_openai.set_key(SUBJECTS["alice"], ALICE_KEY)
    for content, headers, status in [(b'{"key":', {"Content-Type": "application/json"}, 422),
                                     (b'key=never-echo-me', {"Content-Type": "text/plain"}, 415)]:
        response = client.put(PATH, content=content, headers={"Origin": ORIGIN, **headers})
        assert response.status_code == status
        assert response.headers["cache-control"] == "no-store"
        assert "never-echo-me" not in response.text

    def fail_seal(key):
        raise OSError("must not expose " + key)

    with monkeypatch.context() as patch:
        patch.setattr(credentials, "seal", fail_seal)
        response = client.put(PATH, json={"key": BOB_KEY}, headers={"Origin": ORIGIN})
        assert response.status_code == 422
        assert BOB_KEY not in response.text and SUBJECTS["alice"] not in response.text
    assert personal_openai.read(SUBJECTS["alice"]) == ALICE_KEY


def test_policy_change_and_missing_subject_revoke_access(account_client):
    app, client = account_client
    client.get("/test/login/alice")
    app.state.google_auth = dataclasses.replace(app.state.google_auth,
        policy=AccountPolicy(True, frozenset({"bob@example.test"}), frozenset()))
    assert client.get(PATH).status_code == 401
    # A policy-admitted email without a Google subject is not enough to select a key row.
    client.get("/test/login-without-sub")
    assert client.get(PATH).status_code == 401


def test_google_disabled_mode_cannot_store_personal_keys(lab_env):
    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    with TestClient(app, base_url=ORIGIN) as client:
        for method in ("GET", "PUT", "DELETE"):
            response = client.request(method, PATH, json={"key": ALICE_KEY}, headers={"Origin": ORIGIN})
            assert response.status_code == 401
            assert response.headers["cache-control"] == "no-store"


def test_personal_key_operations_preserve_server_and_submission_credentials(account_client, set_env):
    from app.config import get_settings
    from app.submission import grading_key

    _, client = account_client
    set_env(OPENAI_API_KEY="sk-test-common-server", RAG_GRADING_OPENAI_API_KEY="sk-test-grading")
    db.add(RunnerAuth(id=1, token_digest="rrun-digest-kept", issued_at="2026-11-27T00:00:00Z"))
    client.get("/test/login/alice")
    assert client.put(PATH, json={"key": ALICE_KEY}, headers={"Origin": ORIGIN}).status_code == 200
    assert client.delete(PATH, headers={"Origin": ORIGIN}).status_code == 204
    assert get_settings().openai_api_key == "sk-test-common-server"
    assert grading_key.grading_openai_key() == "sk-test-grading"
    assert db.scalar(select(RunnerAuth.token_digest)) == "rrun-digest-kept"


def test_personal_router_is_mounted_without_restoring_lab_api_key_route(lab_env, set_env):
    from app.api.main import create_app

    set_env(GOOGLE_OAUTH_ENABLED="0")
    with TestClient(create_app(serve_web=False)) as client:
        assert client.get(PATH).status_code == 401
        assert client.get("/api/api-key").status_code == 404
