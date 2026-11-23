"""FastAPI 앱 조립과 진입점.

    uvicorn app.api.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import os

from fastapi import Depends, FastAPI

from app.api.auth import GoogleAuth, configure_google
from app.api.deps import browser_access
from app.api.routes import (
    api_keys,
    artifacts,
    documents,
    embedding_versions,
    experiments,
    indexes,
    mcp,
    pipeline,
    runs,
    search_versions,
    session,
    workbench,
)
from app.api.web import configure_web
from app.config import ROOT


def health() -> dict:
    return {"ok": True}


def create_app(*, serve_web: bool = True) -> FastAPI:
    app = FastAPI(title="Brother RAG Research Lab API")
    configure_google(app, GoogleAuth.from_env())

    app.include_router(session.router, prefix="/api")
    # browser_access: Google 로그인 세션 또는 개인 API 키(Authorization: Bearer)가 있어야 한다.
    for module in (pipeline, documents, embedding_versions, search_versions, indexes, runs, experiments, artifacts,
                   workbench, mcp, api_keys):
        app.include_router(module.router, prefix="/api", dependencies=[Depends(browser_access)])
    app.add_api_route("/api/health", health)

    configure_web(app, ROOT / "web", serve_web=serve_web)
    return app


app = create_app(serve_web=os.getenv("RAG_SERVE_WEB", "1") != "0")
