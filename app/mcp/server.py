"""Dedicated Streamable HTTP MCP service for saved RAG outputs.

    uvicorn app.mcp.server:create_app --factory --port 8504
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit

from mcp.server.auth.routes import build_metadata
from mcp.server.auth.settings import (
    AuthSettings,
    ClientRegistrationOptions,
    RevocationOptions,
)
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

from app.api.http import secure_url
from app.mcp import tools
from app.mcp.connect import connect_endpoint
from app.mcp.oauth import SCOPE, SnapshotOAuth

RESOURCE_METADATA = "/.well-known/oauth-protected-resource"
AUTHORIZATION_METADATA = "/.well-known/oauth-authorization-server"


def _origin(name: str, default: str = "") -> str:
    value = os.getenv(name, default).rstrip("/")
    parts = secure_url(value)
    if parts is None or parts.path:
        raise ValueError(f"{name} must be the HTTPS origin of the service (HTTP allowed on loopback).")
    return value


def _patch_sdk_routes(app: Starlette, mcp: FastMCP) -> None:
    """SDK 가 만든 OAuth 메타데이터 경로를 클라이언트들이 기대하는 모양으로 고친다."""
    # Gemini also discovers resource metadata at the root well-known URL.
    resource_route = next(route for route in app.routes if route.path == f"{RESOURCE_METADATA}/mcp")
    app.routes.append(Route(RESOURCE_METADATA, resource_route.endpoint, methods=["GET", "OPTIONS"]))

    # The SDK accepts public clients but omits them from authorization server metadata.
    async def metadata(request: Request) -> JSONResponse:
        settings = mcp.settings.auth
        data = build_metadata(settings.issuer_url, None, settings.client_registration_options,
                              settings.revocation_options).model_dump(mode="json", exclude_none=True)
        data["token_endpoint_auth_methods_supported"].append("none")
        data["authorization_response_iss_parameter_supported"] = True
        return JSONResponse(data, headers={"Cache-Control": "no-store"})

    app.routes.insert(0, Route(AUTHORIZATION_METADATA, metadata, methods=["GET"]))


def create_app() -> Starlette:
    origin = _origin("RAG_MCP_PUBLIC_URL", "http://127.0.0.1:8504")
    lab = _origin("RAG_MCP_LAB_URL", "http://127.0.0.1:8000")
    oauth = SnapshotOAuth(origin)
    local_host = f"127.0.0.1:{os.getenv('RAG_MCP_PORT', '8504')}"
    mcp = FastMCP(
        "Brother RAG Lab",
        instructions=tools.INSTRUCTIONS,
        auth=AuthSettings(issuer_url=origin, resource_server_url=oauth.resource, required_scopes=[SCOPE],
                          client_registration_options=ClientRegistrationOptions(
                              enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
                          revocation_options=RevocationOptions(enabled=True)),
        auth_server_provider=oauth,
        stateless_http=True,
        json_response=True,
        max_request_body_size=64 * 1024,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[urlsplit(origin).netloc, local_host], allowed_origins=[origin]),
    )
    tools.register(mcp)
    mcp.custom_route("/connect", methods=["GET", "POST"])(connect_endpoint(oauth, origin, lab))

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    app = mcp.streamable_http_app()
    _patch_sdk_routes(app, mcp)
    return app
