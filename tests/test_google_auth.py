import base64
import hashlib
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from authlib.integrations.starlette_client.apps import StarletteOAuth2App
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey

from app.accounts import AccountPolicy
from app.api.auth import CALLBACK_PATH, GoogleAuth, configure_google
from app.api.deps import browser_access
from app.api.routes import session

ORIGIN = "https://lab.example.test"
ISSUER = "https://accounts.google.com"
CLIENT_ID = "lab-test.apps.googleusercontent.com"
ALLOWED = "member@example.test"


@pytest.fixture
def oauth_client(lab_env, monkeypatch):
    settings = GoogleAuth(CLIENT_ID, "test-client-secret", "s" * 48, ORIGIN + CALLBACK_PATH,
                          ORIGIN, AccountPolicy(True, frozenset({ALLOWED}), frozenset()))
    app = FastAPI()
    configure_google(app, settings)
    app.include_router(session.router, prefix="/api")

    @app.api_route("/protected", methods=["GET", "POST"], dependencies=[Depends(browser_access)])
    def protected():
        return {"ok": True}

    key = RSAKey.generate_key(2048, parameters={"kid": "test-google"})
    claims = {"email": ALLOWED, "email_verified": True}
    calls = []

    async def metadata(self):
        return {"issuer": ISSUER, "authorization_endpoint": ISSUER + "/o/oauth2/v2/auth",
                "id_token_signing_alg_values_supported": ["RS256"]}

    async def jwks(self, **kwargs):
        return {"keys": [key.as_dict(private=False)]}

    async def exchange(self, **kwargs):
        calls.append(kwargs)
        now = int(time.time())
        token = jwt.encode({"alg": "RS256", "kid": "test-google"},
                           {"aud": CLIENT_ID, "iss": ISSUER, "sub": "google-account", "iat": now,
                            "exp": now + 600, **claims}, key)
        return {"id_token": token, "access_token": "ignored-by-app"}

    monkeypatch.setattr(StarletteOAuth2App, "load_server_metadata", metadata)
    monkeypatch.setattr(StarletteOAuth2App, "fetch_jwk_set", jwks)
    monkeypatch.setattr(StarletteOAuth2App, "fetch_access_token", exchange)
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
        yield client, claims, calls


def start_login(client):
    response = client.get("/api/auth/google/login")
    assert response.status_code == 302
    cookie = response.headers["set-cookie"].lower()
    assert "; httponly" in cookie and "; secure" in cookie
    parsed = urlsplit(response.headers["location"])
    assert parsed.netloc == "accounts.google.com"
    args = {key: values[0] for key, values in parse_qs(parsed.query).items()}
    assert args["code_challenge_method"] == "S256"
    assert args["redirect_uri"] == ORIGIN + CALLBACK_PATH
    return args


def test_google_session_protects_api_and_can_log_out(oauth_client, monkeypatch):
    client, claims, calls = oauth_client
    assert client.get("/protected").status_code == 401
    config = client.get("/api/session").json()
    assert config["google_enabled"] and config["google_user"] is None
    args = start_login(client)
    claims["nonce"] = args["nonce"]
    result = client.get(CALLBACK_PATH, params={"state": args["state"], "code": "test-code"})
    assert result.headers["location"] == "/"
    challenge = base64.urlsafe_b64encode(hashlib.sha256(calls[0]["code_verifier"].encode()).digest()).decode().rstrip("=")
    assert challenge == args["code_challenge"]
    assert client.get("/api/session").json()["google_user"] == ALLOWED
    assert client.get("/protected").status_code == 200
    assert client.post("/protected", headers={"Origin": "https://another.example.test"}).status_code == 403
    assert client.post("/protected", headers={"Origin": ORIGIN}).status_code == 200
    assert client.post("/api/auth/logout").status_code == 403
    assert client.post("/api/auth/logout", headers={"Origin": ORIGIN}).status_code == 204
    assert client.get("/protected").status_code == 401
    monkeypatch.setenv("LAB_TOKEN", "automation-token")
    monkeypatch.setenv("LAB_PASSWORD", "team-password")
    for name, value in (
        ("X-Lab-Token", "automation-token"),
        ("X-Lab-Password", "team-password"),
        ("X-Lab-Credential", base64.b64encode(b"team-password").decode()),
    ):
        assert client.post("/protected", headers={name: value, "Origin": ORIGIN}).status_code == 401
    assert client.get("/api/session").json() == config


@pytest.mark.parametrize("case", ["state", "nonce", "unverified", "unlisted"])
def test_invalid_oauth_callback_cannot_grant_access(oauth_client, case):
    client, claims, calls = oauth_client
    args = start_login(client)
    claims["nonce"] = args["nonce"]
    if case == "state":
        args["state"] = "invalid-state"
    elif case == "nonce":
        claims["nonce"] = "invalid-nonce"
    elif case == "unverified":
        claims["email_verified"] = False
    else:
        claims["email"] = "outsider@example.test"
    location = client.get(CALLBACK_PATH, params={"state": args["state"], "code": "test-code"}).headers["location"]
    assert location == ("/?auth=failed" if case in {"state", "nonce"} else "/?auth=denied")
    assert client.get("/protected").status_code == 401
    if case == "state":
        assert not calls


def test_google_requires_allowlist_when_enabled(monkeypatch):
    for key, value in {"ENABLED": "1", "CLIENT_ID": CLIENT_ID, "CLIENT_SECRET": "test",
                       "SESSION_SECRET": "s" * 48, "REDIRECT_URI": ORIGIN + CALLBACK_PATH}.items():
        monkeypatch.setenv(f"GOOGLE_OAUTH_{key}", value)
    monkeypatch.delenv("GOOGLE_OAUTH_ALLOWED_EMAILS", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_HOSTED_DOMAINS", raising=False)
    with pytest.raises(RuntimeError, match="allowed"):
        GoogleAuth.from_env()


@pytest.mark.parametrize("destination", [
    "/records?id=" + "a" * 64 + "&tab=reproduction",
    "/settings?section=openai&return_to=%2Frecords%3Fid%3D" + "a" * 64 + "%26tab%3Dreproduction",
    "/api/auth/cli/approve?code=ABC123EF",
    "/records?id=" + "a" * 64 + "&tab=reproduction&purpose=submission&return_record=" + "b" * 64,
    "https://outside.example.test/records",
    "/settings?section=openai&return_to=%252F%252Foutside.example.test",
])
def test_login_restores_only_the_requested_internal_screen(oauth_client, destination):
    from app.api.auth import post_login_destination
    client, claims, calls = oauth_client
    started = client.get("/api/auth/google/login", params={"next": destination})
    args = {key: values[0] for key, values in parse_qs(urlsplit(started.headers["location"]).query).items()}
    claims["nonce"] = args["nonce"]
    result = client.get(CALLBACK_PATH, params={"state": args["state"], "code": "test-code"})
    assert result.status_code == 303
    assert result.headers["location"] == post_login_destination(destination)
    assert client.get("/api/session").json()["google_user"] == ALLOWED
    assert "test-code" not in result.headers["location"]
    assert "ignored-by-app" not in result.headers["location"]
    # A later login without next must not reuse an earlier destination.
    args = start_login(client)
    claims["nonce"] = args["nonce"]
    assert client.get(CALLBACK_PATH, params={"state": args["state"], "code": "next-code"}).headers["location"] == "/"
