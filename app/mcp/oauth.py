"""Authorize a client to read pinned results using a one-time code from the lab."""
from __future__ import annotations

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session
from app.storage.models import McpClient, McpCredential

import hashlib
import re
import secrets
import time
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from app.accounts import AccountPolicy
from app.storage import db

SCOPE = "rag:read"
APPROVAL_SECONDS = 600
ACCESS_SECONDS = 3600
GOOGLE_CALLBACK_HOSTS = (
    "oauth-redirect.googleusercontent.com",
    "oauth-redirect-sandbox.googleusercontent.com",
    "oauth-redirect-test.googleusercontent.com",
)


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _issue(session: Session, kind: str, seconds: int | None, payload: dict) -> str:
    secret = secrets.token_urlsafe(32)
    session.add(McpCredential(digest=_digest(secret), kind=kind,
        expires_at=int(time.time()) + seconds if seconds is not None else 0, payload=payload))
    session.flush()
    return secret


def _credential(session: Session, kind: str, secret: str, *, take: bool = False) -> dict | None:
    if not 30 <= len(secret) <= 128:
        return None
    conditions = (McpCredential.digest == _digest(secret), McpCredential.kind == kind,
                  or_(McpCredential.expires_at == 0, McpCredential.expires_at > int(time.time())))
    statement = delete(McpCredential).where(*conditions).returning(McpCredential) if take else select(McpCredential).where(*conditions)
    return db.to_dict(session.scalar(statement))


def _cleanup(session: Session) -> None:
    session.execute(delete(McpCredential).where(McpCredential.expires_at.between(1, int(time.time()))))


def _allowed_account(row: dict) -> bool:
    """연결한 계정이 아직 로그인 허용 목록에 있는지 (목록에서 빠지면 연결도 더 쓰지 못한다)."""
    return AccountPolicy.from_env().admits(row["payload"].get("owner"), row["payload"].get("hosted_domain"))


def issue_connection(owner: str, hosted_domain: str | None = None) -> dict:
    """라이브러리 연결 승인 코드: 승인한 클라이언트는 owner 가 고정한 결과를 모두 읽는다."""
    with db.transaction() as session:
        _cleanup(session)
        code = _issue(session, "approval", APPROVAL_SECONDS, {"owner": owner, "hosted_domain": hosted_domain})
    return {"code": code, "expires_in": APPROVAL_SECONDS}


def revoke_connections(owner: str) -> None:
    db.execute(delete(McpCredential).where(McpCredential.payload["owner"].as_string() == owner))


def allowed_callback(uri: str) -> bool:
    value = urlsplit(uri)
    if value.username or value.password or value.query or value.fragment:
        return False
    if value.scheme == "https" and value.netloc == "chatgpt.com":
        return (value.path == "/connector_platform_oauth_redirect"
                or bool(re.fullmatch(r"/connector/oauth/[A-Za-z0-9_-]+", value.path)))
    if value.scheme == "https" and value.netloc == "claude.ai":
        return value.path == "/api/mcp/auth_callback"
    if value.scheme == "https" and value.netloc in GOOGLE_CALLBACK_HOSTS:
        return bool(re.fullmatch(r"/[ar]/[A-Za-z0-9_.-]+", value.path))
    return (value.scheme == "http" and value.hostname in ("127.0.0.1", "localhost")
            and value.port is not None and bool(re.fullmatch(r"/callback(?:/[A-Za-z0-9_-]+)?", value.path)))


class SnapshotOAuth:
    def __init__(self, origin: str):
        self.origin = origin
        self.issuer = origin + "/"
        self.resource = origin + "/mcp"

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        record = db.scalar(select(McpClient.info).where(McpClient.client_id == client_id))
        return OAuthClientInformationFull.model_validate(record) if record else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = client_info.redirect_uris or []
        if not uris or len(uris) > 10 or not all(allowed_callback(str(uri)) for uri in uris):
            raise RegistrationError("invalid_redirect_uri", "Use a supported ChatGPT, Claude, Codex, or Gemini callback.")
        db.add(McpClient(client_id=client_info.client_id, info=client_info.model_dump(mode="json")))

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and params.resource != self.resource:
            raise AuthorizeError("invalid_request", "The requested resource is not this MCP server.")
        if params.scopes and set(params.scopes) != {SCOPE}:
            raise AuthorizeError("invalid_scope", "Only rag:read is available.")
        with db.transaction() as session:
            _cleanup(session)
            request = _issue(session, "pending", APPROVAL_SECONDS,
                             {"client_id": client.client_id, "params": params.model_dump(mode="json")})
        return f"{self.origin}/connect?request={request}"

    def pending(self, request: str) -> bool:
        with db.session() as session:
            return _credential(session, "pending", request) is not None

    def approve(self, request: str, approval: str) -> str | None:
        with db.transaction() as session:
            waiting = _credential(session, "pending", request)
            grant = _credential(session, "approval", approval)
            if waiting is None or grant is None or not _allowed_account(grant):
                return None
            params = AuthorizationParams.model_validate(waiting["payload"]["params"])
            session.execute(delete(McpCredential).where(McpCredential.digest.in_((waiting["digest"], grant["digest"]))))
            code = _issue(session, "code", 120, {
                "client_id": waiting["payload"]["client_id"], "scopes": [SCOPE],
                "code_challenge": params.code_challenge, "redirect_uri": str(params.redirect_uri),
                "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                "owner": grant["payload"]["owner"],
                "hosted_domain": grant["payload"].get("hosted_domain"),
            })
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state, iss=self.issuer)

    async def load_authorization_code(self, client: OAuthClientInformationFull, code: str) -> AuthorizationCode | None:
        with db.session() as session:
            row = _credential(session, "code", code)
        if not row or row["payload"]["client_id"] != client.client_id or not _allowed_account(row):
            return None
        return AuthorizationCode(code=code, expires_at=row["expires_at"], resource=self.resource, **row["payload"])

    def _tokens(self, session, client_id: str, row: dict, scopes: list[str], refresh: str | None = None) -> OAuthToken:
        payload = {"client_id": client_id, "scopes": scopes, "owner": row["payload"]["owner"],
                   "hosted_domain": row["payload"].get("hosted_domain")}
        access = _issue(session, "access", ACCESS_SECONDS, payload)
        # A library connection remains refreshable until the user disconnects it.
        if refresh is None:
            refresh = _issue(session, "refresh", None, payload)
        return OAuthToken(access_token=access, refresh_token=refresh, expires_in=ACCESS_SECONDS, scope=" ".join(scopes))

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, code: AuthorizationCode) -> OAuthToken:
        with db.transaction() as session:
            row = _credential(session, "code", code.code, take=True)
            if row is None or row["payload"]["client_id"] != client.client_id or not _allowed_account(row):
                raise TokenError("invalid_grant", "The authorization code expired or was already used.")
            return self._tokens(session, client.client_id, row, code.scopes)

    async def load_refresh_token(self, client: OAuthClientInformationFull, token: str) -> RefreshToken | None:
        with db.session() as session:
            row = _credential(session, "refresh", token)
        if not row or row["payload"]["client_id"] != client.client_id or not _allowed_account(row):
            return None
        return RefreshToken(token=token, expires_at=row["expires_at"] or None, **row["payload"])

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, token: RefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        # Gemini's persistent linking expects the same refresh token in every response.
        google_client = all(urlsplit(str(uri)).netloc in GOOGLE_CALLBACK_HOSTS for uri in client.redirect_uris or [])
        with db.transaction() as session:
            row = _credential(session, "refresh", token.token, take=not google_client)
            if row is None or row["payload"]["client_id"] != client.client_id or not _allowed_account(row):
                raise TokenError("invalid_grant", "Reconnect to refresh the library access.")
            return self._tokens(session, client.client_id, row, scopes, token.token if google_client else None)

    async def load_access_token(self, token: str) -> AccessToken | None:
        with db.session() as session:
            row = _credential(session, "access", token)
        if row is None or not _allowed_account(row):
            return None
        return AccessToken(token=token, expires_at=row["expires_at"], resource=self.resource,
                           claims={"owner": row["payload"]["owner"]}, **row["payload"])

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        kind = "access" if isinstance(token, AccessToken) else "refresh"
        with db.transaction() as session:
            row = _credential(session, kind, token.token)
            if row is not None:
                session.execute(delete(McpCredential).where(McpCredential.kind.in_(("access", "refresh")),
                    McpCredential.payload["client_id"].as_string() == token.client_id,
                    McpCredential.payload["owner"].as_string() == row["payload"]["owner"]))
