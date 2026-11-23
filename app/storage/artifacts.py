"""SQLite 산출물 저장소. 기존 실행 기록의 상대 경로를 저장 키로 사용한다."""
from __future__ import annotations

import io
import json
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from sqlite3 import Blob
from typing import Any, Iterable

import numpy as np
from pydantic import BaseModel

from app.config import get_settings
from app.storage import db

LEGACY_PATTERNS = (
    "parsed/*.jsonl",
    "indexes/*/chunks.jsonl",
    "indexes/*/manifest.json",
    "indexes/*/vectors.npy",
    "indexes/*/bm25.json",
    "runs/*.json",
    "traces/*/*.json",
    "experiments/*/results.json",
)
CATEGORIES = {pattern.split("/", 1)[0] for pattern in LEGACY_PATTERNS}
FORMATS = {"json", "jsonl", "npy"}
artifact_work: ContextVar[str | None] = ContextVar("artifact_work", default=None)


@contextmanager
def work_artifacts(work_id: str):
    token = artifact_work.set(work_id)
    try:
        yield
    finally:
        artifact_work.reset(token)


def _referenced_work(key: str) -> str | None:
    category, identifier, *_ = key.split("/")
    conn = db.get_conn()
    if category == "traces":
        row = conn.execute("SELECT work_id FROM work_traces WHERE trace_id=?", (identifier,)).fetchone()
    elif category == "indexes":
        row = conn.execute("SELECT work_id FROM index_versions WHERE index_version=?", (identifier,)).fetchone()
    elif category == "runs":
        row = conn.execute(
            "SELECT w.work_id FROM runs r JOIN work_traces w USING (trace_id) WHERE r.run_id=?",
            (Path(identifier).stem,),
        ).fetchone()
    elif category == "parsed" and "__step_" in identifier:
        attempt_id = Path(identifier).stem.rsplit("__", 1)[-1]
        row = conn.execute("SELECT work_id FROM rag_work_outputs WHERE attempt_id=?", (attempt_id,)).fetchone()
    else:
        return None
    return row["work_id"] if row else None


def _key(path: str | Path) -> str:
    p = Path(path)
    if p.is_absolute():
        p = p.resolve().relative_to(get_settings().artifact_dir.resolve())
    if len(p.parts) < 2 or p.parts[0] not in CATEGORIES or ".." in p.parts or p.suffix[1:] not in FORMATS:
        raise ValueError(f"잘못된 산출물 경로: {path}")
    return p.as_posix()


def _save(key: str, payload: bytes, updated_at: str, *, overwrite: bool = True) -> int:
    category, _ = key.split("/", 1)
    format_name = Path(key).suffix[1:]
    on_conflict = ("DO UPDATE SET byte_count=excluded.byte_count, updated_at=excluded.updated_at, payload=excluded.payload"
                   if overwrite else "DO NOTHING")
    return db.get_conn().execute(
        "INSERT INTO artifacts (path, category, format, byte_count, updated_at, payload, work_id) VALUES (?,?,?,?,?,?,?) "
        f"ON CONFLICT(path) {on_conflict}",
        (key, category, format_name, len(payload), updated_at, payload, artifact_work.get() or _referenced_work(key)),
    ).rowcount


def _write(path: str | Path, payload: bytes) -> None:
    _save(_key(path), payload, datetime.now(timezone.utc).isoformat())


def read_bytes(path: str | Path) -> bytes:
    key = _key(path)
    row = db.get_conn().execute("SELECT payload FROM artifacts WHERE path=?", (key,)).fetchone()
    if row is not None:
        return row["payload"]
    root = get_settings().artifact_dir.resolve()
    legacy_path = (root / key).resolve()
    if not legacy_path.is_relative_to(root):
        raise ValueError(f"잘못된 산출물 경로: {path}")
    return legacy_path.read_bytes()


def artifact_exists(path: str | Path) -> bool:
    key = _key(path)
    if db.get_conn().execute("SELECT 1 FROM artifacts WHERE path=?", (key,)).fetchone():
        return True
    root = get_settings().artifact_dir.resolve()
    return (root / key).resolve().is_file()


def list_artifacts(category: str, search: str = "", *, limit: int = 50, offset: int = 0,
                   owner: str | None = None) -> list[dict[str, Any]]:
    return db.query(
        "SELECT a.path, a.format, a.byte_count, a.updated_at FROM artifacts a "
        "LEFT JOIN rag_work w ON w.work_id=a.work_id "
        "WHERE a.category=? AND instr(lower(a.path), lower(?)) > 0 AND (a.work_id IS NULL OR w.owner=?) "
        "ORDER BY a.updated_at DESC, a.path LIMIT ? OFFSET ?",
        (category, search, owner, limit, offset),
    )


def import_legacy_artifacts() -> int:
    """기존 파일의 내용을 복사한다. 동일한 키가 DB에 있으면 그 값을 유지한다."""
    root = get_settings().artifact_dir.resolve()
    count = 0
    conn = db.get_conn()
    for pattern in LEGACY_PATTERNS:
        for path in root.glob(pattern):
            if not path.resolve().is_relative_to(root) or not path.is_file():
                continue
            key = path.relative_to(root).as_posix()
            if conn.execute("SELECT 1 FROM artifacts WHERE path=?", (key,)).fetchone():
                continue
            try:
                updated = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
                payload = path.read_bytes()
            except FileNotFoundError:
                continue
            count += _save(key, payload, updated, overwrite=False)
    return count


def _to_jsonable(obj: Any) -> Any:
    return obj.model_dump(mode="json") if isinstance(obj, BaseModel) else obj


def write_json(path: str | Path, obj: Any) -> int:
    payload = json.dumps(_to_jsonable(obj), ensure_ascii=False, indent=2, default=str).encode()
    _write(path, payload)
    return len(payload)


def write_jsonl(path: str | Path, rows: Iterable[Any]) -> None:
    lines = (json.dumps(_to_jsonable(row), ensure_ascii=False, default=str) for row in rows)
    _write(path, "".join(f"{line}\n" for line in lines).encode())


def write_array(path: str | Path, array: np.ndarray) -> None:
    buffer = io.BytesIO()
    np.save(buffer, array, allow_pickle=False)
    _write(path, buffer.getvalue())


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
    key = _key(path)
    conn = db.get_conn()
    entry = conn.execute("SELECT rowid FROM artifacts WHERE path=?", (key,)).fetchone()
    if entry is None:
        with io.BytesIO(read_bytes(key)) as buffer:
            line = next(islice((line for line in buffer if line.strip()), row, None), None)
    else:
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
