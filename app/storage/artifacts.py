"""SQLite 산출물 저장소 (artifacts 테이블). 키는 '<분류>/<…>.<json|jsonl|npy>' 모양의 상대 경로다."""
from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from sqlite3 import Blob
from typing import Any, Iterable

import numpy as np
from pydantic import BaseModel

from app.config import get_settings
from app.storage import access, db

# 산출물 키 = '<분류>/…'. 분류마다 쓰는 곳: parsed(파싱), indexes(인덱스 빌드), runs(질의 실행),
# traces(큰 Trace 입력·출력), experiments(실험 결과)
CATEGORIES = ("parsed", "indexes", "runs", "traces", "experiments")
FORMATS = {"json", "jsonl", "npy"}


def _key(path: str | Path) -> str:
    p = Path(path)
    if p.is_absolute():
        p = p.resolve().relative_to(get_settings().artifact_dir.resolve())
    if len(p.parts) < 2 or p.parts[0] not in CATEGORIES or ".." in p.parts or p.suffix[1:] not in FORMATS:
        raise ValueError(f"잘못된 산출물 경로: {path}")
    return p.as_posix()


def _write(path: str | Path, payload: bytes, work_id: str | None) -> None:
    """저장(같은 키면 덮어씀). work_id: 개인 작업의 산출물이면 그 작업 (주인만 볼 수 있다)."""
    key = _key(path)
    db.get_conn().execute(
        "INSERT INTO artifacts (path, category, format, byte_count, updated_at, payload, work_id) VALUES (?,?,?,?,?,?,?) "
        "ON CONFLICT(path) DO UPDATE SET byte_count=excluded.byte_count, updated_at=excluded.updated_at, "
        "payload=excluded.payload, work_id=excluded.work_id",
        (key, key.split("/", 1)[0], Path(key).suffix[1:], len(payload), datetime.now(timezone.utc).isoformat(),
         payload, work_id))


def read_bytes(path: str | Path) -> bytes:
    row = db.get_conn().execute("SELECT payload FROM artifacts WHERE path=?", (_key(path),)).fetchone()
    if row is None:
        raise FileNotFoundError(f"산출물이 없습니다: {path}")
    return row["payload"]


def list_artifacts(category: str, owner: str, search: str = "", *, limit: int = 50,
                   offset: int = 0) -> list[dict[str, Any]]:
    return db.query(
        "SELECT a.path, a.format, a.byte_count, a.updated_at FROM artifacts a "
        f"WHERE a.category=? AND instr(lower(a.path), lower(?)) > 0 AND {access.work_visible('a.work_id')} "
        "ORDER BY a.updated_at DESC, a.path LIMIT ? OFFSET ?",
        (category, search, owner, limit, offset),
    )


def artifact_visible(path: str, owner: str) -> bool:
    return db.get_conn().execute(f"SELECT 1 FROM artifacts a WHERE a.path=? AND {access.work_visible('a.work_id')}",
                                 (path, owner)).fetchone() is not None


def _require_visible(path: str, owner: str) -> None:
    if not artifact_visible(path, owner):
        raise KeyError("저장된 산출물을 찾을 수 없습니다.")


def read_visible_bytes(path: str, owner: str) -> bytes:
    _require_visible(path, owner)
    return read_bytes(path)


def read_item(path: str, owner: str, row: int) -> dict[str, Any]:
    """JSON 전체 또는 JSONL·NPY의 한 행(1부터)과 형태를 읽는다."""
    _require_visible(path, owner)
    fmt = Path(path).suffix[1:]
    result = {"path": path, "format": fmt, "rows": None, "shape": None, "dtype": None}
    if fmt == "json":
        return {**result, "data": read_json(path)}

    data = read_jsonl(path) if fmt == "jsonl" else read_array(path)
    row_count = len(data)
    if row > max(1, row_count):
        raise IndexError("산출물 행 범위를 벗어났습니다.")
    item = data[row - 1] if row_count else None
    if fmt == "npy":
        result.update(shape=list(data.shape), dtype=str(data.dtype))
        if item is not None:
            item = item.tolist()
    return {**result, "rows": row_count, "data": item}


def _to_jsonable(obj: Any) -> Any:
    return obj.model_dump(mode="json") if isinstance(obj, BaseModel) else obj


def write_json(path: str | Path, obj: Any, *, work_id: str | None = None) -> int:
    payload = json.dumps(_to_jsonable(obj), ensure_ascii=False, indent=2, default=str).encode()
    _write(path, payload, work_id)
    return len(payload)


def write_jsonl(path: str | Path, rows: Iterable[Any], *, work_id: str | None = None) -> None:
    lines = (json.dumps(_to_jsonable(row), ensure_ascii=False, default=str) for row in rows)
    _write(path, "".join(f"{line}\n" for line in lines).encode(), work_id)


def write_array(path: str | Path, array: np.ndarray, *, work_id: str | None = None) -> None:
    buffer = io.BytesIO()
    np.save(buffer, array, allow_pickle=False)
    _write(path, buffer.getvalue(), work_id)


def read_json(path: str | Path) -> Any:
    return json.loads(read_bytes(path))


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    try:
        data = read_bytes(path)
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in data.splitlines() if line.strip()]


class _BlobReader(io.RawIOBase):
    def __init__(self, blob: Blob):
        super().__init__()
        self.blob = blob

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        data = self.blob.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)


def read_jsonl_row(path: str | Path, row: int) -> dict[str, Any] | None:
    """JSONL 산출물의 row 번째 줄만 읽는다 (큰 파싱 결과를 통째로 읽지 않게)."""
    conn = db.get_conn()
    entry = conn.execute("SELECT rowid FROM artifacts WHERE path=?", (_key(path),)).fetchone()
    if entry is None:
        raise FileNotFoundError(f"산출물이 없습니다: {path}")
    with conn.blobopen("artifacts", "payload", entry["rowid"], readonly=True) as blob:
        with io.BufferedReader(_BlobReader(blob)) as buffer:
            line = next(islice((line for line in buffer if line.strip()), row, None), None)
    return json.loads(line) if line is not None else None


def read_array(path: str | Path) -> np.ndarray:
    array = np.load(io.BytesIO(read_bytes(path)), allow_pickle=False)
    if not isinstance(array, np.ndarray):
        array.close()
        raise ValueError(f"NumPy 배열을 읽을 수 없습니다: {path}")
    return array
