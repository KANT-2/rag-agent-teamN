"""FastAPI 앱 조립과 진입점.

    uvicorn app.api.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import os
import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.auth import GoogleAuth, configure_google
from app.api.deps import ErrorResponse, browser_access
from app.api.routes import (
    jobs,
    personal_openai,
    records,
    session,
    submission_keys,
    submission_runner,
    submissions,
    team_members,
)
from app.api.web import configure_web
from app.config import ROOT, git_commit_sha
from app.core.http import close_http_client


async def _error_response(request: Request, exc: ErrorResponse) -> JSONResponse:
    return JSONResponse({**exc.extra, "detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    try:
        yield
    finally:
        close_http_client()


def create_app(*, serve_web: bool = True) -> FastAPI:
    app = FastAPI(title="Brother RAG Research Lab API", lifespan=_lifespan)
    app.add_exception_handler(ErrorResponse, _error_response)
    from app.api.compression import ApiReadCompression
    app.add_middleware(ApiReadCompression)
    configure_google(app, GoogleAuth.from_env())
    from app.api.cli_sessions import configure as configure_cli_sessions
    configure_cli_sessions(app)
    deployed_sha = os.getenv("GIT_COMMIT_SHA", "").strip() or git_commit_sha()
    app.state.submission_commit_sha = deployed_sha if deployed_sha and re.fullmatch(r"[0-9a-f]{40}", deployed_sha) else None

    app.include_router(session.router, prefix="/api")
    app.include_router(personal_openai.router, prefix="/api")
    app.include_router(submission_runner.router)  # GET /health 와 Runner 프로토콜 (로그인과 무관)
    app.include_router(records.router, prefix="/api")
    from app.api.routes.replays import router as replay_router
    app.include_router(replay_router, prefix="/api")
    # 관리 API는 Google 로그인 세션으로 접근한다.
    for module in (team_members, jobs, submission_keys, submissions):
        app.include_router(module.router, prefix="/api", dependencies=[Depends(browser_access)])

    configure_web(app, ROOT / "web", serve_web=serve_web)
    return app


app = create_app(serve_web=os.getenv("RAG_SERVE_WEB", "1") != "0")
