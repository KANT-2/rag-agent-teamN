"""FastAPI 앱 조립과 진입점.

    uvicorn app.api.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import os
import re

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
    personal_openai,
    pipeline,
    runs,
    search_versions,
    session,
    submission_keys,
    submission_runner,
    submissions,
    workbench,
)
from app.api.web import configure_web
from app.config import ROOT, git_commit_sha


def health() -> dict:
    return {"ok": True}


def create_app(*, serve_web: bool = True) -> FastAPI:
    app = FastAPI(title="Brother RAG Research Lab API")
    configure_google(app, GoogleAuth.from_env())
    deployed_sha = os.getenv("GIT_COMMIT_SHA", "").strip() or git_commit_sha()
    app.state.submission_commit_sha = deployed_sha if deployed_sha and re.fullmatch(r"[0-9a-f]{40}", deployed_sha) else None

    app.include_router(session.router, prefix="/api")
    app.include_router(submission_runner.router)
    # browser_access: Google 로그인 세션 또는 개인 API 키(Authorization: Bearer)가 있어야 한다.
    for module in (pipeline, documents, embedding_versions, search_versions, indexes, runs, experiments, artifacts,
                   workbench, mcp, api_keys, personal_openai, submission_keys, submissions):
        app.include_router(module.router, prefix="/api", dependencies=[Depends(browser_access)])
    app.add_api_route("/api/health", health)

    configure_web(app, ROOT / "web", serve_web=serve_web)
    return app


app = create_app(serve_web=os.getenv("RAG_SERVE_WEB", "1") != "0")
