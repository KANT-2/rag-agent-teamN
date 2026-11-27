"""SQLite 산출물 저장소 (artifacts 테이블). 키는 '<분류>/<…>.<json|jsonl|npy>' 모양의 상대 경로다."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from app.storage.models import Artifact

import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from pydantic import BaseModel

from app.storage import db

# 산출물 키 = '<분류>/…'. 분류마다 쓰는 곳: parsed(파싱), indexes(인덱스 빌드), runs(질의 실행),
# traces(큰 Trace 입력·출력), experiments(실험 결과)
CATEGORIES = ("parsed", "indexes", "runs", "traces", "experiments")
FORMATS = {"json", "jsonl", "npy"}


def _key(path: str | Path) -> str:
    p = Path(path)
    if len(p.parts) < 2 or p.parts[0] not in CATEGORIES or ".." in p.parts or p.suffix[1:] not in FORMATS:
        raise ValueError(f"잘못된 산출물 경로: {path}")
    return p.as_posix()


def _write(path: str | Path, payload: bytes) -> None:
    key = _key(path)
    # work_id 는 예전 단계별 작업의 산출물 표시다. 새로 쓰는 산출물은 모두 공유 산출물이다.
    statement = insert(Artifact).values(path=key, category=key.split("/", 1)[0], format=Path(key).suffix[1:],
        byte_count=len(payload), updated_at=datetime.now(timezone.utc).isoformat(), payload=payload, work_id=None)
    db.execute(statement.on_conflict_do_update(index_elements=[Artifact.path], set_={
        name: getattr(statement.excluded, name) for name in ("byte_count", "updated_at", "payload", "work_id")}))


def read_bytes(path: str | Path) -> bytes:
    payload = db.scalar(select(Artifact.payload).where(Artifact.path == _key(path)))
    if payload is None:
        raise FileNotFoundError(f"산출물이 없습니다: {path}")
    return payload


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


def read_array(path: str | Path) -> np.ndarray:
    array = np.load(io.BytesIO(read_bytes(path)), allow_pickle=False)
    if not isinstance(array, np.ndarray):
        array.close()
        raise ValueError(f"NumPy 배열을 읽을 수 없습니다: {path}")
    return array
