"""Page the saved attempts and collections in an immutable work output."""
from functools import lru_cache
from pathlib import Path

from app.records.files import iter_jsonl
from app.records.paging import selected_rows


@lru_cache(maxsize=8)
def runs(path: str) -> list:
    return [{"index": index, "stage": row["stage"], "attempt_id": row.get("attempt_id"),
             "started_at": row.get("started_at")} for index, row in enumerate(iter_jsonl(path))]


@lru_cache(maxsize=2)
def _run(path: str, index: int) -> dict:
    if not 0 <= index < len(runs(path)):
        raise ValueError("저장된 작업 실행 범위를 벗어났습니다.")
    return selected_rows(Path(path), [index])[0]


def items(path: str, index: int, collection: str, offset: int, limit: int) -> dict:
    row = _run(path, index)
    payload = row.get("payload")
    if not isinstance(payload, dict):
        payload = {"rows": payload}
    lists = {key: value for key, value in payload.items() if isinstance(value, list)}
    if collection and collection not in lists:
        raise ValueError("이 실행에 해당 결과 항목이 없습니다.")
    key = collection or ("rows" if "rows" in lists else next(iter(lists), ""))
    values = lists.get(key, [])
    return {"summary": row.get("summary"), "properties": {k: v for k, v in payload.items() if k not in lists},
            "collections": {k: len(v) for k, v in lists.items()}, "collection": key,
            "items": values[offset:offset + limit], "offset": offset, "total": len(values)}
