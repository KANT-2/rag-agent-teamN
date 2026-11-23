"""FastAPI 앱: /api 아래에 자원별 라우터를 붙이고, 웹 화면(web/)을 내려준다.

Google OAuth 를 켜면 /api/session 을 뺀 모든 /api 경로에 Google 로그인 세션이 필요하다.
긴 작업(인덱스 빌드, 실험 실행, 단계 실행)은 작업 큐에 넣고 ID 를 돌려준다 → Worker 가 처리.

    uvicorn app.api.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI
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

app = FastAPI(title="Brother RAG Research Lab API")
configure_google(app, GoogleAuth.from_env())

app.include_router(session.router, prefix="/api")
for module in (pipeline, documents, indexes, runs, experiments, artifacts, workbench):
    app.include_router(module.router, prefix="/api", dependencies=[Depends(browser_access)])


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


class FrontendAssets(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


web_root: Path = ROOT / "web"
if web_root.is_dir():
    app.mount("/assets", FrontendAssets(directory=web_root), name="web-assets")


@app.get("/", include_in_schema=False)
def home():
    index = web_root / "index.html"
    return FileResponse(index, headers={"Cache-Control": "no-cache"}) if index.is_file() else RedirectResponse("/docs")
