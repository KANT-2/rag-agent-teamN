"""Share a record through git: commit records/<id>/ on the current branch and push it.

Index artifacts and stage traces are tracked with Git LFS (.gitattributes). Without git-lfs the commit would
store them as plain files (GitHub rejects files over 100 MB), so sharing requires git-lfs unless `allow_no_lfs`.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.records.files import verify


class ShareError(RuntimeError):
    pass


def _git(args: list[str], cwd: Path, *, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=600)
    if check and result.returncode:
        raise ShareError(f"git {' '.join(args[:2])}: {result.stderr.strip()[-600:]}")
    return result.stdout.strip()


def share(record_dir: Path, *, remote: str = "origin", push: bool = True, allow_no_lfs: bool = False) -> dict[str, Any]:
    record_dir = Path(record_dir).resolve()
    if record_dir.name.endswith('.replay.json'):
        from app.replays.share import share as share_replay
        return share_replay(record_dir, remote=remote, push=push, allow_no_lfs=allow_no_lfs)
    manifest = verify(record_dir)
    top = Path(_git(["rev-parse", "--show-toplevel"], record_dir))
    relative = record_dir.relative_to(top).as_posix()
    if relative != f"records/{manifest.record_id}":
        raise ShareError(f"기록은 저장소의 records/{manifest.record_id}/ 에 있어야 합니다 (지금 {relative}).")
    paths = [f"{relative}/{p}" for p in manifest.files]
    attributes = subprocess.run(["git", "check-attr", "--stdin", "filter"], cwd=top, input="\n".join(paths),
                                capture_output=True, text=True, timeout=60).stdout.splitlines()
    lfs_files = [line.split(": ", 1)[0] for line in attributes if line.endswith(": filter: lfs")]
    expected = [p for p in paths if p.split("/", 2)[2].startswith(("index/", "stages/")) or p.endswith(("/stages.jsonl", "/outputs.jsonl"))]
    if missing := sorted(set(expected) - set(lfs_files)):
        raise ShareError(".gitattributes 에 기록 LFS 설정이 없습니다: " + ", ".join(missing[:3]))
    if lfs_files and shutil.which("git-lfs") is None and not allow_no_lfs:
        raise ShareError(f"git-lfs 가 없어 색인·단계 파일 {len(lfs_files)}개를 LFS 로 올릴 수 없습니다. git-lfs 를 설치하세요 "
                         "(일반 파일로 올리려면 --allow-no-lfs).")
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], top)
    if branch == "HEAD":
        raise ShareError("브랜치가 아닌 커밋(detached HEAD)에서는 공유할 수 없습니다. 브랜치를 만드세요.")
    _git(["add", "--", relative], top)
    staged = _git(["diff", "--cached", "--name-only", "--", relative], top)
    committed = False
    if staged:
        _git(["commit", "-q", "-m", f"Add experiment record {manifest.record_id}: {manifest.title}", "--", relative], top)
        committed = True
    commit = _git(["rev-parse", "HEAD"], top)
    if push:
        _git(["push", "-q", remote, f"HEAD:refs/heads/{branch}"], top)
    return {"record_id": manifest.record_id, "branch": branch, "commit": commit, "committed": committed, "pushed": push}
