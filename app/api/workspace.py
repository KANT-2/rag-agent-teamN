"""웹에서 기존 작업 스크립트와 YAML 설정을 편집한다."""
from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from pathlib import Path, PurePosixPath

import yaml
from fastapi import HTTPException

from app.config import ROOT
from app.storage import db

FILE_TYPES = {"scripts": {".py"}, "configs": {".yaml", ".yml"}}
MAX_BYTES = 256 * 1024


def _path(key: str) -> Path:
    parts = PurePosixPath(key).parts
    if ("\\" not in key and len(parts) == 2 and parts[0] in FILE_TYPES and PurePosixPath(key).as_posix() == key
            and PurePosixPath(parts[1]).suffix in FILE_TYPES[parts[0]]):
        folder = ROOT / parts[0]
        file = folder / parts[1]
        if not folder.is_symlink() and not file.is_symlink() and file.is_file():
            return file
    raise HTTPException(404, "편집 가능한 파일을 찾을 수 없습니다.")


def files() -> list[str]:
    return [
        f"{folder}/{file.name}"
        for folder, suffixes in FILE_TYPES.items()
        if not (ROOT / folder).is_symlink()
        for file in sorted((ROOT / folder).glob("*"))
        if file.suffix in suffixes and not file.is_symlink() and file.is_file()
    ]


def _revision(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_bytes(path: Path) -> bytes:
    with path.open("rb") as file:
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "파일 크기가 편집 한도를 초과합니다.")
    return data


def _response(key: str, data: bytes) -> dict[str, str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "UTF-8 파일만 편집할 수 있습니다.") from exc
    return {"path": key, "text": text, "revision": _revision(data)}


def read_file(key: str) -> dict[str, str]:
    return _response(key, _read_bytes(_path(key)))


def _validate(path: Path, text: str) -> None:
    try:
        if path.suffix == ".py":
            compile(text, path.name, "exec")
        elif not isinstance(yaml.safe_load(text), dict):
            raise ValueError("YAML 설정은 매핑으로 작성하세요.")
    except (SyntaxError, ValueError, yaml.YAMLError) as exc:
        raise HTTPException(422, detail=str(exc)) from exc


def update_file(key: str, text: str, revision: str) -> dict[str, str]:
    path = _path(key)
    data = text.encode("utf-8")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "파일 크기가 편집 한도를 초과합니다.")
    with db.operation_lock("workspace_files", hashlib.sha256(key.encode()).hexdigest(), timeout=3) as acquired:
        if not acquired or _revision(_read_bytes(_path(key))) != revision:
            raise HTTPException(409, "파일이 변경되었습니다. 다시 열고 변경 내용을 확인하세요.")
        _validate(path, text)
        mode = stat.S_IMODE(path.stat().st_mode)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".lab-", delete=False) as temporary:
            pending = Path(temporary.name)
            try:
                os.fchmod(temporary.fileno(), mode)
                temporary.write(data)
                temporary.flush()
                os.fsync(temporary.fileno())
                os.replace(pending, path)
            finally:
                pending.unlink(missing_ok=True)
    return _response(key, data)
