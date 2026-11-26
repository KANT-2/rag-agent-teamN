"""React 진입점과 정적 파일의 HTTP 제공."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

WEB_SCREENS = frozenset({"jobs", "home", "rag-work", "traces", "experiments", "submission", "pdf", "chunking",
                         "embedding", "retrieval", "artifacts", "settings"})


class FrontendAssets(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def configure_web(app: FastAPI, web_root: Path, *, serve_web: bool) -> None:
    if serve_web and web_root.is_dir():
        assets = FrontendAssets(directory=web_root)
        app.mount("/assets", GZipMiddleware(assets, minimum_size=1024, compresslevel=4), name="web-assets")

    @app.get("/{screen}", include_in_schema=False)
    @app.get("/", include_in_schema=False)
    def frontend(request: Request):
        screen = request.path_params.get("screen", "home")
        if screen not in WEB_SCREENS:
            raise HTTPException(404, "Not Found")
        index = web_root / "index.html"
        if serve_web and index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        if request.url.path == "/":
            return RedirectResponse("/docs")
        raise HTTPException(404, "Not Found")
