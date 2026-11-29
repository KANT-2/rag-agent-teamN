"""Page immutable JSONL artifacts by byte position; retain complete rows only for the requested page."""
from __future__ import annotations

import json
from array import array
from functools import lru_cache
from pathlib import Path


def _identity(path: Path) -> tuple[str, int, int]:
    stat = path.stat()
    return str(path), stat.st_size, stat.st_mtime_ns


@lru_cache(maxsize=16)
def _offsets(identity: tuple[str, int, int]) -> array:
    positions = array('Q')
    with open(identity[0], 'rb') as stream:
        while True:
            position = stream.tell()
            line = stream.readline()
            if not line:
                break
            if line.strip():
                positions.append(position)
    return positions


def _row(stream, position: int) -> dict:
    stream.seek(position)
    return json.loads(stream.readline().decode('utf-8-sig'))


@lru_cache(maxsize=16)
def _by_level(identity: tuple[str, int, int]) -> dict[str, array]:
    grouped: dict[str, array] = {}
    with open(identity[0], 'rb') as stream:
        for position in _offsets(identity):
            level = _row(stream, position).get('level') or ''
            grouped.setdefault(level, array('Q')).append(position)
    return grouped


def _base_offsets(identity, level):
    return _by_level(identity).get(level, ()) if level else _offsets(identity)


@lru_cache(maxsize=16)
def _matches(identity: tuple[str, int, int], query: str, level: str,
             extra_question_ids: tuple[str, ...]) -> array:
    positions = array('Q')
    extra = set(extra_question_ids)
    with open(identity[0], 'rb') as stream:
        for position in _base_offsets(identity, level):
            row = _row(stream, position)
            if (row.get('question_id') in extra or
                    query in json.dumps(row, ensure_ascii=False).casefold()):
                positions.append(position)
    return positions


def page_jsonl(path: Path, offset: int, limit: int, *, query: str = '', level: str = '',
               extra_question_ids: tuple[str, ...] = ()) -> dict:
    """Stable file order, complete matching total, and exact rows at any page boundary.

    Artifact blob paths identify immutable contents. Size/mtime also invalidate indexes for
    temporary files used before publication. Search caches store positions, never row bodies.
    """
    identity = _identity(Path(path))
    query = query.casefold()
    positions = (_matches(identity, query, level, tuple(sorted(set(extra_question_ids))))
                 if query else _base_offsets(identity, level))
    offset, limit = max(0, offset), max(0, limit)
    with open(identity[0], 'rb') as stream:
        items = [_row(stream, position) for position in positions[offset:offset + limit]]
    return {'items': items, 'total': len(positions), 'offset': offset, 'limit': limit}


def selected_rows(path: Path, indices: list[int]) -> list[dict]:
    positions = _offsets(_identity(path))
    with path.open("rb") as stream:
        return [_row(stream, positions[index]) for index in indices]
