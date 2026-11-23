"""저장된 산출물(파싱 결과·인덱스 파일·실행 결과·Trace 본문·실험 결과) 탐색과 내려받기."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.deps import Owner
from app.storage.artifacts import (
    artifact_visible,
    list_artifacts,
    read_array,
    read_bytes,
    read_json,
    read_jsonl,
)

router = APIRouter()
Category = Literal["runs", "experiments", "traces", "indexes", "parsed"]
MIME_TYPES = {".json": "application/json", ".jsonl": "application/x-ndjson", ".npy": "application/octet-stream"}


@router.get("/artifacts")
def artifacts(category: Category, owner: Owner, search: str = "", limit: int = Query(50, ge=1, le=100),
              offset: int = Query(0, ge=0)) -> list[dict]:
    return list_artifacts(category, owner, search.strip(), limit=limit, offset=offset)


def _suffix(path: str, owner: str) -> str:
    if not artifact_visible(path, owner):
        raise HTTPException(404, "저장된 산출물을 찾을 수 없습니다.")
    return Path(path).suffix


@router.get("/artifacts/item")
def artifact_item(path: str, owner: Owner, row: int = Query(1, ge=1)) -> dict:
    """JSON 은 통째로, JSONL·NPY 는 row 번째(1부터) 행 하나."""
    suffix = _suffix(path, owner)
    result: dict[str, Any] = {"path": path, "format": suffix[1:], "rows": None, "shape": None, "dtype": None}
    if suffix == ".json":
        result["data"] = read_json(path)
        return result
    data = read_jsonl(path) if suffix == ".jsonl" else read_array(path)
    if suffix == ".npy":
        result.update(shape=list(data.shape), dtype=str(data.dtype))
    result["rows"] = len(data)
    if row > max(1, len(data)):
        raise HTTPException(416, "산출물 행 범위를 벗어났습니다.")
    item = data[row - 1] if len(data) else None
    result["data"] = item.tolist() if suffix == ".npy" and item is not None else item
    return result


@router.get("/artifacts/download")
def artifact_download(path: str, owner: Owner) -> Response:
    suffix = _suffix(path, owner)
    return Response(read_bytes(path), media_type=MIME_TYPES[suffix],
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(Path(path).name)}"})
