"""저장된 산출물(파싱 결과·인덱스 파일·실행 결과·Trace 본문·실험 결과) 탐색과 내려받기."""
from __future__ import annotations

from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.deps import Owner
from app.storage.artifacts import list_artifacts, read_item, read_visible_bytes

router = APIRouter()
Category = Literal["runs", "experiments", "traces", "indexes", "parsed"]
MIME_TYPES = {".json": "application/json", ".jsonl": "application/x-ndjson", ".npy": "application/octet-stream"}


@router.get("/artifacts")
def artifacts(category: Category, owner: Owner, search: str = "", limit: int = Query(50, ge=1, le=100),
              offset: int = Query(0, ge=0)) -> list[dict]:
    return list_artifacts(category, owner, search.strip(), limit=limit, offset=offset)


@router.get("/artifacts/item")
def artifact_item(path: str, owner: Owner, row: int = Query(1, ge=1)) -> dict:
    """JSON 은 통째로, JSONL·NPY 는 row 번째(1부터) 행 하나."""
    try:
        return read_item(path, owner, row)
    except KeyError as exc:
        raise HTTPException(404, exc.args[0]) from exc
    except IndexError as exc:
        raise HTTPException(416, str(exc)) from exc


@router.get("/artifacts/download")
def artifact_download(path: str, owner: Owner) -> Response:
    try:
        data = read_visible_bytes(path, owner)
    except KeyError as exc:
        raise HTTPException(404, exc.args[0]) from exc
    filename = Path(path)
    return Response(data, media_type=MIME_TYPES[filename.suffix],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename.name)}"})
