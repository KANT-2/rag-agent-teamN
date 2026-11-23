"""단계별 캐시 저장소 (SQLite cache_entries).

키는 단계마다 '결과를 결정하는 입력'만으로 만든다(make_key). 값과 함께 처음 계산에 걸린 시간과
비용을 저장해 두어, 적중했을 때 '아낀 시간·비용'을 Trace 와 실험 요약에 남길 수 있다.
  - JSON 으로 바꿀 수 있는 값: kind="json"
  - 벡터(numpy 1차원 배열): kind="vec:<dtype>" — 원래 dtype 그대로 저장해, 캐시를 써도 결과가 같다.
"""
from __future__ import annotations

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert
from app.storage.models import CacheEntry as StoredCache

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from app.config import CACHE_STAGES
from app.schemas.models import utcnow
from app.storage import db

# 캐시 정책 이름(CacheConfig 필드) 중 cache_entries 에 값을 두는 단계. "index" 는 최신 인덱스 재사용 여부만 정한다.
STAGES = tuple(s for s in CACHE_STAGES if s != "index")
_BATCH = 400


def make_key(*parts: Any) -> str:
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]


def readable(mode: str) -> bool:
    return mode in ("read_write", "read")


def writable(mode: str) -> bool:
    return mode in ("read_write", "write")


@dataclass
class CacheEntry:
    value: Any
    compute_ms: float | None
    cost_usd: float | None


@dataclass
class Lookup:
    """cached() 결과. hit=None 이면 캐시를 쓰지 않았다(bypass)."""
    value: Any
    hit: bool | None
    key: str | None
    saved_ms: float | None = None
    saved_cost: float | None = None


def cached(stage: str, mode: str, key_parts: tuple, compute: Callable[[], Any], *,
           cost_of: Callable[[Any], float | None] | None = None,
           encode: Callable[[Any], Any] = lambda v: v, decode: Callable[[Any], Any] = lambda v: v,
           accept: Callable[[Any], bool] | None = None) -> Lookup:
    """캐시 정책(mode)에 따라 저장된 값을 쓰거나 compute() 로 계산해 저장한다.
    encode/decode: 저장할 수 있는 모양(JSON·벡터)과 실제 값 사이의 변환."""
    if mode == "bypass":
        return Lookup(compute(), None, None)
    key = make_key(stage, *key_parts)
    if readable(mode):
        entry = get(stage, key, accept=accept)
        if entry is not None:
            return Lookup(decode(entry.value), True, key, entry.compute_ms, entry.cost_usd)
    t0 = time.perf_counter()
    value = compute()
    if writable(mode):
        put(stage, key, encode(value), compute_ms=(time.perf_counter() - t0) * 1000,
            cost_usd=cost_of(value) if cost_of else None)
    return Lookup(value, False, key)


def _plain(obj: Any) -> Any:
    """numpy 수·배열과 pydantic 모델을 JSON 기본형으로 (문자열로 바뀌지 않게)."""
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    return str(obj)


def _encode(value: Any) -> tuple[str, bytes]:
    if isinstance(value, np.ndarray):
        return f"vec:{value.dtype.str}", np.ascontiguousarray(value).tobytes()
    return "json", json.dumps(value, ensure_ascii=False, default=_plain).encode("utf-8")


def _decode(kind: str, blob: bytes) -> Any:
    if kind.startswith("vec:"):
        return np.frombuffer(blob, dtype=np.dtype(kind[4:])).copy()
    return json.loads(blob)


def get(stage: str, key: str, *, accept: Callable[[Any], bool] | None = None) -> CacheEntry | None:
    entry = db.row(select(StoredCache.kind, StoredCache.value, StoredCache.compute_ms, StoredCache.cost_usd)
                   .where(StoredCache.stage == stage, StoredCache.key == key))
    if entry is None:
        return None
    value = _decode(entry["kind"], entry["value"])
    if accept is not None and not accept(value):
        return None
    db.execute(update(StoredCache).where(StoredCache.stage == stage, StoredCache.key == key)
               .values(hits=StoredCache.hits + 1, last_hit_at=utcnow().isoformat()))
    return CacheEntry(value, entry["compute_ms"], entry["cost_usd"])


def put(stage: str, key: str, value: Any, *, compute_ms: float | None = None, cost_usd: float | None = None) -> None:
    kind, blob = _encode(value)
    statement = insert(StoredCache).values(stage=stage, key=key, kind=kind, value=blob, bytes=len(blob),
        compute_ms=compute_ms, cost_usd=cost_usd, created_at=utcnow().isoformat(), hits=0, last_hit_at=None)
    db.execute(statement.on_conflict_do_update(index_elements=[StoredCache.stage, StoredCache.key], set_={
        name: getattr(statement.excluded, name) for name in
        ("kind", "value", "bytes", "compute_ms", "cost_usd", "created_at", "hits", "last_hit_at")}))


def get_many(stage: str, keys: list[str]) -> dict[str, CacheEntry]:
    out: dict[str, CacheEntry] = {}
    unique = list(dict.fromkeys(keys))
    for i in range(0, len(unique), _BATCH):
        records = db.rows(select(StoredCache.key, StoredCache.kind, StoredCache.value,
                                 StoredCache.compute_ms, StoredCache.cost_usd).where(
            StoredCache.stage == stage, StoredCache.key.in_(unique[i:i + _BATCH])))
        out.update({row["key"]: CacheEntry(_decode(row["kind"], row["value"]), row["compute_ms"], row["cost_usd"])
                    for row in records})
    if out:
        now, found = utcnow().isoformat(), list(out)
        with db.transaction():
            for i in range(0, len(found), _BATCH):
                db.execute(update(StoredCache).where(StoredCache.stage == stage,
                    StoredCache.key.in_(found[i:i + _BATCH])).values(hits=StoredCache.hits + 1, last_hit_at=now))
    return out


def put_many(stage: str, items: dict[str, Any], *, compute_ms_each: float | None = None) -> None:
    with db.transaction():
        for key, value in items.items():
            put(stage, key, value, compute_ms=compute_ms_each)


def stats() -> list[dict[str, Any]]:
    records = db.rows(select(StoredCache.stage, func.count().label("entries"),
        func.sum(StoredCache.bytes).label("bytes"), func.sum(StoredCache.hits).label("hits"),
        func.sum(StoredCache.hits * func.coalesce(StoredCache.compute_ms, 0)).label("saved_ms"),
        func.sum(StoredCache.hits * func.coalesce(StoredCache.cost_usd, 0)).label("saved_cost"),
        func.max(StoredCache.last_hit_at).label("last_hit_at"), func.max(StoredCache.created_at).label("last_write_at"))
        .group_by(StoredCache.stage))
    by_stage = {row["stage"]: row for row in records}
    return [by_stage.get(stage, {"stage": stage, "entries": 0, "bytes": 0, "hits": 0, "saved_ms": 0, "saved_cost": 0,
                                "last_hit_at": None, "last_write_at": None}) for stage in STAGES]


def summary() -> dict[str, Any]:
    stages = stats()
    totals = {key: sum(row[key] or 0 for row in stages) for key in ("entries", "bytes", "hits", "saved_ms", "saved_cost")}
    totals["saved_ms"] = round(totals["saved_ms"], 1)
    totals["saved_cost"] = round(totals["saved_cost"], 6)
    return {"stages": stages, "total": totals}


def clear(stage: str | None = None) -> int:
    statement = delete(StoredCache)
    return db.execute(statement.where(StoredCache.stage == stage) if stage else statement)
