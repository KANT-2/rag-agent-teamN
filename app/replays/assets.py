"""Content-addressed files. A replay owns references, never copies of shared inputs.

The spelling ``chuck`` is the repository's public chunk directory contract.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

DATA_ROOT = 'experiment-data'
KINDS = ('original', 'parse', 'chuck', 'vector', 'settings', 'question', 'replay')
ID = r'^[0-9a-f]{64}$'


def encode(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str) + '\n').encode()


class Ref(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['original', 'parse', 'chuck', 'vector', 'settings', 'question', 'replay']
    id: str = Field(pattern=ID)
    ext: Literal['pdf', 'json', 'jsonl', 'npy', 'md', 'diff', 'csv', 'txt', 'log', 'py', 'yaml']
    bytes: int = Field(ge=0)
    rows: int | None = Field(default=None, ge=0)

    @property
    def path(self) -> str:
        return f'{DATA_ROOT}/{self.kind}/{self.id}.{self.ext}'

    def dump(self):
        return self.model_dump(exclude_none=True)


def ref_path(root: Path, ref: Ref | dict) -> Path:
    ref = Ref.model_validate(ref)
    return root / ref.path


def put(root: Path, kind: str, *, data: bytes | None = None, source: Path | None = None,
        ext: str = 'json', rows: int | None = None) -> dict:
    if source is not None:
        from app.records.files import sha256_file
        digest, size = sha256_file(source), source.stat().st_size
    else:
        assert data is not None
        digest, size = hashlib.sha256(data).hexdigest(), len(data)
    if rows is None and ext == 'jsonl':
        if source is not None:
            from app.records.files import count_rows
            rows = count_rows(source)
        else:
            rows = sum(bool(line.strip()) for line in data.splitlines())
    ref = Ref(kind=kind, id=digest, ext=ext, bytes=size, rows=rows)
    target = root / ref.path
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f'.{target.name}.{os.getpid()}.tmp')
        if source is not None:
            try:
                os.link(source, temporary)
            except OSError:
                shutil.copyfile(source, temporary)
        else:
            temporary.write_bytes(data)
        os.replace(temporary, target)
    return ref.dump()


def json_asset(root: Path, kind: str, value) -> dict:
    return put(root, kind, data=encode(value))


def verify(root: Path, ref: dict) -> Path:
    from app.records.files import sha256_file
    parsed = Ref.model_validate(ref)
    path = root / parsed.path
    if not path.is_file() or path.is_symlink() or path.stat().st_size != parsed.bytes or sha256_file(path) != parsed.id:
        raise ValueError(f'공유 자산의 내용이 ID와 다릅니다: {parsed.path}')
    return path
