"""Write, verify and pack record directories. No database access here, so the CLI and the server share it."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from app.records.schema import MANIFEST, MAX_MANIFEST, FileEntry, Manifest

CHUNK = 1 << 20


def new_record_id(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return f"rec_{now:%Y%m%dT%H%M%S}_{secrets.token_hex(4)}"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def count_rows(path: Path) -> int:
    with path.open("rb") as stream:
        return sum(1 for line in stream if line.strip())


def describe(path: Path) -> FileEntry:
    return FileEntry(sha256=sha256_file(path), bytes=path.stat().st_size,
                     rows=count_rows(path) if path.suffix == ".jsonl" else None)


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))


class RecordWriter:
    """Builds a record directory. Write files first, then `finish()` writes record.json last, so a directory
    without record.json is an unfinished record."""

    def __init__(self, root: Path, record_id: str | None = None):
        self.record_id = record_id or new_record_id()
        self.dir = Path(root) / self.record_id
        if self.dir.exists():
            raise FileExistsError(f"기록 디렉터리가 이미 있습니다: {self.dir}")
        self.dir.mkdir(parents=True)

    def path(self, relative: str) -> Path:
        target = self.dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def write_text(self, relative: str, text: str) -> None:
        self.path(relative).write_text(text, encoding="utf-8")

    def write_bytes(self, relative: str, data: bytes) -> None:
        self.path(relative).write_bytes(data)

    def write_json(self, relative: str, value: Any) -> None:
        self.write_text(relative, json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")

    def write_jsonl(self, relative: str, rows: Iterable[Any]) -> int:
        n = 0
        with self.path(relative).open("w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(dumps(row) + "\n")
                n += 1
        return n

    def copy(self, relative: str, source: Path) -> None:
        shutil.copyfile(source, self.path(relative))

    def finish(self, **fields: Any) -> Manifest:
        fields.pop("agent", None)
        files = {p.relative_to(self.dir).as_posix(): describe(p) for p in sorted(self.dir.rglob("*"))
                 if p.is_file() and p.name != MANIFEST}
        manifest = Manifest.model_validate({**fields, "record_id": self.record_id, "files": files})
        (self.dir / MANIFEST).write_text(json.dumps(manifest.dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return manifest


def load_manifest(directory: Path) -> Manifest:
    raw = (Path(directory) / MANIFEST).read_bytes()
    if len(raw) > MAX_MANIFEST:
        raise ValueError("record.json이 너무 큽니다.")
    return Manifest.model_validate_json(raw)


def verify(directory: Path) -> Manifest:
    """Check that the directory holds exactly the files record.json lists, byte for byte."""
    directory = Path(directory)
    manifest = load_manifest(directory)
    present = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file() and p.name != MANIFEST}
    problems = [f"누락: {p}" for p in sorted(set(manifest.files) - present)]
    problems += [f"목록에 없는 파일: {p}" for p in sorted(present - set(manifest.files))]
    for relative, entry in manifest.files.items():
        if relative not in present:
            continue
        actual = describe(directory / relative)
        if actual != entry:
            problems.append(f"내용 불일치: {relative}")
    if manifest.code.diff_sha256 and manifest.files.get("code.diff", None) is None:
        problems.append("code.diff 가 목록에 없습니다.")
    elif manifest.code.diff_sha256 and manifest.files["code.diff"].sha256 != manifest.code.diff_sha256:
        problems.append("code.diff 해시가 code.diff_sha256 과 다릅니다.")
    if problems:
        raise ValueError("기록 검증 실패: " + "; ".join(problems[:20]))
    return manifest


def read_jsonl_page(path: Path, offset: int, limit: int) -> list[Any]:
    rows: list[Any] = []
    with Path(path).open("rb") as stream:
        index = 0
        for line in stream:
            if not line.strip():
                continue
            if index >= offset:
                rows.append(json.loads(line))
                if len(rows) >= limit:
                    break
            index += 1
    return rows


def environment() -> dict[str, Any]:
    import platform
    from app.config import ROOT
    requirements = ROOT / "requirements.txt"
    return {"python": platform.python_version(),
            "requirements_sha256": sha256_file(requirements) if requirements.exists() else None}


def safe_remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        os.unlink(path)
