"""선택 기능: 브라우저·API 의 Google OpenID Connect 로그인 (GOOGLE_OAUTH_ENABLED=1)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx
from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from joserfc.errors import JoseError
from starlette.middleware.sessions import SessionMiddleware

from app.accounts import AccountPolicy

CALLBACK_PATH = "/api/auth/google/callback"
SESSION_USER = "google_user"
DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
REDIRECT_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


@dataclass(frozen=True)
class GoogleAuth:
    client_id: str
    client_secret: str = field(repr=False)
    session_secret: str = field(repr=False)
    redirect_uri: str
    origin: str
    allowed_emails: frozenset[str]
    allowed_domains: frozenset[str]

    @classmethod
    def from_env(cls) -> GoogleAuth | None:
        if os.getenv("GOOGLE_OAUTH_ENABLED") != "1":
            return None
        client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
        client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
        session_secret = os.getenv("GOOGLE_OAUTH_SESSION_SECRET", "").strip()
        redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "").strip()
        policy = AccountPolicy.from_env()
        allowed_emails, allowed_domains = policy.emails, policy.domains
        if not client_id or not client_secret or len(session_secret) < 32:
            raise RuntimeError("Google OAuth requires client credentials and a session secret of at least 32 characters.")
        if not (allowed_emails or allowed_domains):
            raise RuntimeError("Google OAuth requires allowed user emails or Google Workspace domains.")
        url = urlsplit(redirect_uri)
        local_http = url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not url.hostname or url.username or url.password or url.query or url.fragment
                or url.path != CALLBACK_PATH or (url.scheme != "https" and not local_http)):
            raise RuntimeError(f"Google OAuth redirect URI must point to {CALLBACK_PATH} over HTTPS (HTTP on localhost).")
        return cls(client_id, client_secret, session_secret, redirect_uri, f"{url.scheme}://{url.netloc}",
                   allowed_emails, allowed_domains)

    def admits(self, claims) -> bool:
        """확인된 이메일이고 허용 목록(계정 또는 Workspace 도메인)에 있으면 참."""
        email, domain = claims.get("email"), claims.get("hd")
        policy = AccountPolicy(True, self.allowed_emails, self.allowed_domains)
        return (claims.get("email_verified") is True and isinstance(email, str)
                and policy.admits(email, domain if isinstance(domain, str) else None))


def google_settings(request: Request | None) -> GoogleAuth | None:
    return getattr(request.app.state, "google_auth", None) if request is not None else None


def google_user(request: Request | None) -> dict | None:
    if request is None:
        return None
    user = request.scope.get("session", {}).get(SESSION_USER)
    settings = google_settings(request)
    return user if settings and user and settings.admits(user) else None


def google_subject(request: Request) -> str | None:
    subject = (google_user(request) or {}).get("sub")
    return subject if isinstance(subject, str) and subject else None


LOCAL_OWNER = "local"  # 로그인을 끈 로컬 실행에서의 주인 이름
API_KEY_OWNER = "api_key_owner"  # browser_access 가 개인 API 키를 확인하면 request.state 에 남기는 이름


def bearer_token(request: Request) -> str | None:
    """Authorization: Bearer <키> 의 키. 헤더가 없거나 Bearer 가 아니면 None."""
    scheme, _, token = request.headers.get("authorization", "").strip().partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and token else None


def api_key_user(request: Request | None) -> str | None:
    """개인 API 키(Bearer)로 들어온 요청이면 키를 발급한 계정 이메일."""
    return getattr(request.state, API_KEY_OWNER, None) if request is not None else None


def current_owner(request: Request) -> str:
    """요청한 사람: API 키를 발급한 계정 또는 로그인한 Google 계정 이메일, 로그인을 껐으면 LOCAL_OWNER."""
    return api_key_user(request) or (google_user(request) or {}).get("email", LOCAL_OWNER)


def require_same_origin(request: Request, settings: GoogleAuth) -> None:
    if request.headers.get("origin") != settings.origin:
        raise HTTPException(403, "로그인 세션을 사용하는 변경 요청은 앱과 같은 출처에서 보내야 합니다.")


def configure_google(app: FastAPI, settings: GoogleAuth | None) -> None:
    if settings is None:
        return
    app.state.google_auth = settings
    secure_cookie = settings.origin.startswith("https://")
    app.add_middleware(
        SessionMiddleware, secret_key=settings.session_secret,
        session_cookie="__Host-rag_google_session" if secure_cookie else "rag_google_session",
        https_only=secure_cookie, same_site="lax", max_age=8 * 60 * 60,
    )
    oauth = OAuth()
    google = oauth.register(
        "google", client_id=settings.client_id, client_secret=settings.client_secret,
        server_metadata_url=DISCOVERY_URL, client_kwargs={"scope": "openid email", "code_challenge_method": "S256"},
    )

    @app.get("/api/auth/google/login", include_in_schema=False)
    async def google_login(request: Request):
        try:
            response = await google.authorize_redirect(request, settings.redirect_uri)
        except (OAuthError, httpx.HTTPError, ValueError):
            return RedirectResponse("/?auth=unavailable", status_code=303, headers=REDIRECT_HEADERS)
        response.headers.update(REDIRECT_HEADERS)
        return response

    @app.get(CALLBACK_PATH, include_in_schema=False)
    async def google_callback(request: Request):
        try:
            token = await google.authorize_access_token(request)
        except (OAuthError, JoseError, httpx.HTTPError, ValueError):
            return RedirectResponse("/?auth=failed", status_code=303, headers=REDIRECT_HEADERS)
        claims = token.get("userinfo")
        if not token.get("id_token") or not claims or not claims.get("sub") or not settings.admits(claims):
            return RedirectResponse("/?auth=denied", status_code=303, headers=REDIRECT_HEADERS)
        request.session.clear()
        request.session[SESSION_USER] = {key: claims[key] for key in ("sub", "email", "email_verified", "hd") if key in claims}
        return RedirectResponse("/", status_code=303, headers=REDIRECT_HEADERS)

    @app.post("/api/auth/logout")
    def google_logout(request: Request) -> Response:
        require_same_origin(request, settings)
        request.session.clear()
        return Response(status_code=204, headers=REDIRECT_HEADERS)
