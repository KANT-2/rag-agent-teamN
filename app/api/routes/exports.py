"""Local bundle export. Selection is checked using the caller's regular visibility."""
import tempfile
from pathlib import Path

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.api.deps import Owner, http_errors
from app.remote_sync.bundle import export_bundle

router = APIRouter(prefix="/exports")


@router.get("/bundle")
def bundle(owner: Owner, items: list[str] = Query(min_length=1, max_length=100), device: str = Query(default="내 컴퓨터", min_length=1, max_length=120)):
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as stream:
        path = Path(stream.name)
    try:
        with http_errors():
            export_bundle(items, owner, path, device)
        return FileResponse(path, media_type="application/zip", filename="rag-lab-bundle.zip",
            headers={"Cache-Control": "no-store"}, background=BackgroundTask(path.unlink, missing_ok=True))
    except BaseException:
        path.unlink(missing_ok=True)
        raise
