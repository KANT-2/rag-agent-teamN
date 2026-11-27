"""선택 기능: 브라우저·API 의 Google OpenID Connect 로그인 (GOOGLE_OAUTH_ENABLED=1)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from joserfc.errors import JoseError
from starlette.middleware.sessions import SessionMiddleware

from app.accounts import AccountPolicy
from app.api.http import secure_url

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
    policy: AccountPolicy  # 로그인을 허용할 계정·Workspace 도메인

    @classmethod
    def from_env(cls) -> GoogleAuth | None:
        if os.getenv("GOOGLE_OAUTH_ENABLED") != "1":
            return None
        client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
        client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
        session_secret = os.getenv("GOOGLE_OAUTH_SESSION_SECRET", "").strip()
        redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "").strip()
        policy = AccountPolicy.from_env()
        if not client_id or not client_secret or len(session_secret) < 32:
            raise RuntimeError("Google OAuth requires client credentials and a session secret of at least 32 characters.")
        if not (policy.emails or policy.domains):
            raise RuntimeError("Google OAuth requires allowed user emails or Google Workspace domains.")
        url = secure_url(redirect_uri)
        if url is None or url.path != CALLBACK_PATH:
            raise RuntimeError(f"Google OAuth redirect URI must point to {CALLBACK_PATH} over HTTPS (HTTP on localhost).")
        return cls(client_id, client_secret, session_secret, redirect_uri, f"{url.scheme}://{url.netloc}", policy)

    def admits(self, claims) -> bool:
        """확인된 이메일이고 허용 목록(계정 또는 Workspace 도메인)에 있으면 참."""
        email, domain = claims.get("email"), claims.get("hd")
        return (claims.get("email_verified") is True and isinstance(email, str)
                and self.policy.admits(email, domain if isinstance(domain, str) else None))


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


def bearer_token(request: Request) -> str | None:
    """Authorization: Bearer <키> 의 키. 헤더가 없거나 Bearer 가 아니면 None."""
    scheme, _, token = request.headers.get("authorization", "").strip().partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and token else None


def current_owner(request: Request) -> str:
    """로그인한 Google 계정 이메일. 로그인을 끈 로컬 실행에서는 LOCAL_OWNER."""
    return (google_user(request) or {}).get("email", LOCAL_OWNER)


def require_same_origin(request: Request, settings: GoogleAuth) -> None:
    if request.headers.get("origin") != settings.origin:
        raise HTTPException(403, "로그인 세션을 사용하는 변경 요청은 앱과 같은 출처에서 보내야 합니다.")


def post_login_destination(value: str) -> str:
    """Only restore the CLI approval or the personal-key/record screens this app uses."""
    if not isinstance(value,str) or len(value)>2048 or value!=value.strip() or any(ord(char)<32 or ord(char)==127 for char in value):
        return '/'
    if re.fullmatch(r'/api/auth/cli/approve\?code=[A-F0-9]{8}',value):
        return value
    try:
        url=urlsplit(value)
        if url.scheme or url.netloc or url.fragment or url.path not in {'/settings','/records'}:return '/'
        values=parse_qs(url.query,keep_blank_values=True,strict_parsing=True)
    except ValueError:
        return '/'
    if any(len(items)!=1 for items in values.values()):return '/'
    params={key:items[0] for key,items in values.items()}
    if url.path=='/records':
        if set(params)-{'id','tab','purpose','return_record'} or not re.fullmatch(r'(?:[a-f0-9]{64}|rec_\d{8}T\d{6}_[a-f0-9]{8})',params.get('id','')):return '/'
        if 'tab' in params and params['tab'] not in {'overview','documents','chunks','vectors','questions','stages','reports','reproduction'}:return '/'
        if 'purpose' in params and params['purpose']!='submission':return '/'
        if 'return_record' in params and (params.get('purpose')!='submission' or not re.fullmatch(r'(?:[a-f0-9]{64}|rec_\d{8}T\d{6}_[a-f0-9]{8})',params['return_record'])):return '/'
        return '/records?'+urlencode(params)
    if set(params)-{'section','return_to'} or params.get('section')!='openai':return '/'
    if 'return_to' in params:
        if not params['return_to'].startswith('/records?'):return '/'
        target=post_login_destination(params['return_to'])
        if not target.startswith('/records?'):return '/'
        params['return_to']=target
    return '/settings?'+urlencode(params)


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
        request.session['after_login'] = post_login_destination(request.query_params.get('next',''))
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
        destination = post_login_destination(request.session.get('after_login','/'))
        request.session.clear()
        request.session[SESSION_USER] = {key: claims[key] for key in ("sub", "email", "email_verified", "hd") if key in claims}
        return RedirectResponse(destination, status_code=303, headers=REDIRECT_HEADERS)

    @app.post("/api/auth/logout")
    def google_logout(request: Request) -> Response:
        require_same_origin(request, settings)
        request.session.clear()
        return Response(status_code=204, headers=REDIRECT_HEADERS)
