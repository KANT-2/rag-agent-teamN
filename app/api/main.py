"""FastAPI 앱: /api 아래에 자원별 라우터를 붙이고, 웹 화면(web/)을 내려준다.

Google OAuth 를 켜면 /api/session 을 뺀 모든 /api 경로에 Google 로그인 세션이 필요하다.
긴 작업(인덱스 빌드, 실험 실행, 단계 실행)은 작업 큐에 넣고 ID 를 돌려준다 → Worker 가 처리.

    uvicorn app.api.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import os

from fastapi import Depends, FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.auth import GoogleAuth, configure_google
from app.api.deps import browser_access
from app.api.routes import (
    artifacts,
    documents,
    experiments,
    indexes,
    pipeline,
    runs,
    session,
    workbench,
)
from app.config import ROOT

def health() -> dict:
    return {"ok": True}


class FrontendAssets(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(*, serve_web: bool = True) -> FastAPI:
    app = FastAPI(title="Brother RAG Research Lab API")
    configure_google(app, GoogleAuth.from_env())

    app.include_router(session.router, prefix="/api")
    for module in (pipeline, documents, indexes, runs, experiments, artifacts, workbench):
        app.include_router(module.router, prefix="/api", dependencies=[Depends(browser_access)])
    app.add_api_route("/api/health", health)

    web_root = ROOT / "web"
    if serve_web and web_root.is_dir():
        assets = FrontendAssets(directory=web_root)
        app.mount("/assets", GZipMiddleware(assets, minimum_size=1024, compresslevel=4), name="web-assets")

    @app.get("/", include_in_schema=False)
    def home():
        index = web_root / "index.html"
        if serve_web and index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return RedirectResponse("/docs")

    return app


app = create_app(serve_web=os.getenv("RAG_SERVE_WEB", "1") != "0")
