"""React 진입점과 정적 파일의 HTTP 제공."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles


class FrontendAssets(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def configure_web(app: FastAPI, web_root: Path, *, serve_web: bool) -> None:
    if serve_web and web_root.is_dir():
        assets = FrontendAssets(directory=web_root)
        app.mount("/assets", GZipMiddleware(assets, minimum_size=1024, compresslevel=4), name="web-assets")

    @app.get("/", include_in_schema=False)
    def home():
        index = web_root / "index.html"
        if serve_web and index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return RedirectResponse("/docs")
