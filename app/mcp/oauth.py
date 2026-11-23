"""Authorize a client to read pinned results using a one-time code from the lab."""
from __future__ import annotations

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
from app.mcp import snapshots
from app.storage import db

SCOPE = "rag:read"
APPROVAL_SECONDS = 600
ACCESS_SECONDS = 3600
REFRESH_SECONDS = 30 * 24 * 3600
GOOGLE_CALLBACK_HOSTS = (
    "oauth-redirect.googleusercontent.com",
    "oauth-redirect-sandbox.googleusercontent.com",
    "oauth-redirect-test.googleusercontent.com",
)


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _issue(conn, kind: str, seconds: int | None, snapshot_id: str | None = None, payload: dict | None = None) -> str:
    secret = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO rag_mcp_credentials (digest, kind, snapshot_id, expires_at, payload) VALUES (?, ?, ?, ?, ?)",
        (_digest(secret), kind, snapshot_id, int(time.time()) + seconds if seconds is not None else 0, db.dumps(payload or {})),
    )
    return secret


def _credential(conn, kind: str, secret: str, *, take: bool = False) -> dict | None:
    if not 30 <= len(secret) <= 128:
        return None
    where = """WHERE digest=? AND kind=? AND (expires_at=0 OR expires_at>?)
        AND (snapshot_id IS NULL OR EXISTS (
            SELECT 1 FROM rag_mcp_snapshots s WHERE s.snapshot_id=rag_mcp_credentials.snapshot_id
        ))"""
    query = ("DELETE FROM rag_mcp_credentials " + where + " RETURNING *" if take
             else "SELECT * FROM rag_mcp_credentials " + where)
    row = conn.execute(query, (_digest(secret), kind, int(time.time()))).fetchone()
    return db.row_to_dict(row, ("payload",))


def _cleanup(conn) -> None:
    conn.execute("DELETE FROM rag_mcp_credentials WHERE expires_at BETWEEN 1 AND ?", (int(time.time()),))


def _allowed_account(row: dict) -> bool:
    email = row["payload"].get("owner")
    if email is None and row["snapshot_id"] is not None:
        pin = db.get_conn().execute("SELECT owner FROM rag_mcp_snapshots WHERE snapshot_id=?",
                                    (row["snapshot_id"],)).fetchone()
        email = pin["owner"] if pin else None
    return AccountPolicy.from_env().admits(email, row["payload"].get("hosted_domain"))


def issue_approval(work_id: str, owner: str, snapshot_id: str, hosted_domain: str | None = None) -> dict:
    with db.transaction() as conn:
        snapshots.lookup(snapshot_id, work_id, owner)
        _cleanup(conn)
        code = _issue(conn, "approval", APPROVAL_SECONDS, snapshot_id, {"hosted_domain": hosted_domain})
    return {"code": code, "expires_in": APPROVAL_SECONDS}


def issue_connection(owner: str, hosted_domain: str | None = None) -> dict:
    with db.transaction() as conn:
        _cleanup(conn)
        code = _issue(conn, "approval", APPROVAL_SECONDS, payload={"owner": owner, "hosted_domain": hosted_domain})
    return {"code": code, "expires_in": APPROVAL_SECONDS}


def revoke_connections(owner: str) -> None:
    db.get_conn().execute(
        "DELETE FROM rag_mcp_credentials WHERE json_extract(payload, '$.owner')=? OR snapshot_id IN "
        "(SELECT snapshot_id FROM rag_mcp_snapshots WHERE owner=?)", (owner, owner),
    )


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
        row = db.get_conn().execute("SELECT info FROM rag_mcp_clients WHERE client_id=?", (client_id,)).fetchone()
        return OAuthClientInformationFull.model_validate_json(row["info"]) if row else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = client_info.redirect_uris or []
        if not uris or len(uris) > 10 or not all(allowed_callback(str(uri)) for uri in uris):
            raise RegistrationError("invalid_redirect_uri", "Use a supported ChatGPT, Claude, Codex, or Gemini callback.")
        db.get_conn().execute("INSERT INTO rag_mcp_clients (client_id, info) VALUES (?, ?)",
                              (client_info.client_id, client_info.model_dump_json()))

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and params.resource != self.resource:
            raise AuthorizeError("invalid_request", "The requested resource is not this MCP server.")
        if params.scopes and set(params.scopes) != {SCOPE}:
            raise AuthorizeError("invalid_scope", "Only rag:read is available.")
        conn = db.get_conn()
        _cleanup(conn)
        request = _issue(conn, "pending", APPROVAL_SECONDS,
                         payload={"client_id": client.client_id, "params": params.model_dump(mode="json")})
        return f"{self.origin}/connect?request={request}"

    def pending(self, request: str) -> bool:
        return _credential(db.get_conn(), "pending", request) is not None

    def approve(self, request: str, approval: str) -> str | None:
        with db.transaction() as conn:
            waiting = _credential(conn, "pending", request)
            grant = _credential(conn, "approval", approval)
            if waiting is None or grant is None or not _allowed_account(grant):
                return None
            params = AuthorizationParams.model_validate(waiting["payload"]["params"])
            conn.execute("DELETE FROM rag_mcp_credentials WHERE digest IN (?, ?)", (waiting["digest"], grant["digest"]))
            code = _issue(conn, "code", 120, grant["snapshot_id"], {
                "client_id": waiting["payload"]["client_id"], "scopes": [SCOPE],
                "code_challenge": params.code_challenge, "redirect_uri": str(params.redirect_uri),
                "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                "owner": grant["payload"].get("owner"),
                "hosted_domain": grant["payload"].get("hosted_domain"),
            })
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state, iss=self.issuer)

    async def load_authorization_code(self, client: OAuthClientInformationFull, code: str) -> AuthorizationCode | None:
        row = _credential(db.get_conn(), "code", code)
        if not row or row["payload"]["client_id"] != client.client_id or not _allowed_account(row):
            return None
        return AuthorizationCode(code=code, expires_at=row["expires_at"], resource=self.resource,
                                 subject=row["snapshot_id"], **row["payload"])

    def _tokens(self, conn, client_id: str, row: dict, scopes: list[str], refresh: str | None = None) -> OAuthToken:
        snapshot_id = row["snapshot_id"]
        owner = row["payload"].get("owner")
        payload = {"client_id": client_id, "scopes": scopes, "owner": owner,
                   "hosted_domain": row["payload"].get("hosted_domain")}
        access = _issue(conn, "access", ACCESS_SECONDS, snapshot_id, payload)
        # A library connection remains refreshable until the user disconnects it.
        if refresh is None:
            refresh = _issue(conn, "refresh", None if owner is not None else REFRESH_SECONDS, snapshot_id, payload)
        return OAuthToken(access_token=access, refresh_token=refresh, expires_in=ACCESS_SECONDS, scope=" ".join(scopes))

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, code: AuthorizationCode) -> OAuthToken:
        with db.transaction() as conn:
            row = _credential(conn, "code", code.code, take=True)
            if row is None or row["payload"]["client_id"] != client.client_id or not _allowed_account(row):
                raise TokenError("invalid_grant", "The authorization code expired or was already used.")
            return self._tokens(conn, client.client_id, row, code.scopes)

    async def load_refresh_token(self, client: OAuthClientInformationFull, token: str) -> RefreshToken | None:
        row = _credential(db.get_conn(), "refresh", token)
        if not row or row["payload"]["client_id"] != client.client_id or not _allowed_account(row):
            return None
        return RefreshToken(token=token, expires_at=row["expires_at"] or None, subject=row["snapshot_id"], **row["payload"])

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, token: RefreshToken,
                                     scopes: list[str]) -> OAuthToken:
        # Gemini's persistent linking expects the same refresh token in every response.
        google_client = all(urlsplit(str(uri)).netloc in GOOGLE_CALLBACK_HOSTS for uri in client.redirect_uris or [])
        with db.transaction() as conn:
            row = _credential(conn, "refresh", token.token, take=not google_client)
            if row is None or row["payload"]["client_id"] != client.client_id or not _allowed_account(row):
                raise TokenError("invalid_grant", "Reconnect to refresh the snapshot access.")
            return self._tokens(conn, client.client_id, row, scopes, token.token if google_client else None)

    async def load_access_token(self, token: str) -> AccessToken | None:
        row = _credential(db.get_conn(), "access", token)
        if row is None or not _allowed_account(row):
            return None
        return AccessToken(token=token, expires_at=row["expires_at"], resource=self.resource,
                           subject=row["snapshot_id"], claims={"owner": row["payload"].get("owner")}, **row["payload"])

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        kind = "access" if isinstance(token, AccessToken) else "refresh"
        conn = db.get_conn()
        row = _credential(conn, kind, token.token)
        if row is not None:
            conn.execute("DELETE FROM rag_mcp_credentials WHERE snapshot_id IS ? AND kind IN ('access', 'refresh') "
                         "AND json_extract(payload, '$.client_id')=? AND json_extract(payload, '$.owner') IS ?",
                         (row["snapshot_id"], token.client_id, row["payload"].get("owner")))
