"""The server's bare mirror of the team repository. Records are read from it; reproduction checks out from it.

Remote: RAG_RECORD_GIT_REMOTE, or the `origin` of the checkout the server runs from.
All remote branches are fetched into refs/remotes/origin/*. A record found on a branch is pinned with
refs/records/<record_id> so its objects survive a deleted or force-pushed branch.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from app.config import ROOT

LFS_POINTER = re.compile(rb"^version https://git-lfs\.github\.com/spec/v1\noid sha256:([0-9a-f]{64})\nsize ([0-9]+)\n")
RECORD_PATH = re.compile(r"^records/(rec_[0-9]{8}T[0-9]{6}_[0-9a-f]{8})/(.+)$")


class GitError(RuntimeError):
    pass


def run(args: list[str], cwd: Path, *, timeout: int = 600, input: bytes | None = None,
        check: bool = True, smudge: bool = False) -> subprocess.CompletedProcess:
    """Checkouts keep LFS pointers (GIT_LFS_SKIP_SMUDGE) unless `smudge` asks for the content."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if not smudge:
        env["GIT_LFS_SKIP_SMUDGE"] = "1"
    else:
        env.pop("GIT_LFS_SKIP_SMUDGE", None)
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=timeout, input=input, env=env)
    if check and result.returncode:
        raise GitError(result.stderr.decode("utf-8", "replace").strip()[-800:] or f"git {args[0]} 실패")
    return result


def text(args: list[str], cwd: Path, **kwargs) -> str:
    return run(args, cwd, **kwargs).stdout.decode("utf-8", "replace")


def remote() -> str:
    configured = os.getenv("RAG_RECORD_GIT_REMOTE", "").strip()
    if configured:
        return configured
    if (ROOT / ".git").exists():
        origin = run(["remote", "get-url", "origin"], ROOT, check=False)
        if origin.returncode == 0 and origin.stdout.strip():
            return origin.stdout.decode().strip()
    raise GitError("기록을 읽을 git 저장소가 없습니다. RAG_RECORD_GIT_REMOTE 에 팀 저장소 주소를 지정하세요.")


def mirror_path() -> Path:
    from app.records.store import store_dir
    return store_dir() / "repo.git"


def mirror() -> Path:
    path = mirror_path()
    if not (path / "HEAD").exists():
        path.mkdir(parents=True, exist_ok=True)
        run(["init", "--bare", "-q", str(path)], path.parent)
    return path


def fetch() -> Path:
    repo = mirror()
    run(["fetch", "-q", "--prune", "--no-tags", remote(), "+refs/heads/*:refs/remotes/origin/*"], repo, timeout=1800)
    return repo


def branches(repo: Path) -> dict[str, str]:
    out = text(["for-each-ref", "--format=%(objectname) %(refname)", "refs/remotes/origin/"], repo)
    heads = {}
    for line in out.splitlines():
        sha, ref = line.split(" ", 1)
        heads[ref.removeprefix("refs/remotes/origin/")] = sha
    return heads


@dataclass(frozen=True)
class TreeFile:
    path: str      # path inside the record directory
    blob: str      # git object id
    size: int


def record_trees(repo: Path, commit: str) -> dict[str, dict[str, TreeFile]]:
    """record_id → {relative path → file} for every records/<id>/ directory in the commit."""
    out = run(["ls-tree", "-r", "-l", "-z", commit, "--", "records/"], repo).stdout.decode("utf-8")
    found: dict[str, dict[str, TreeFile]] = {}
    for entry in filter(None, out.split("\0")):
        meta, path = entry.split("\t", 1)
        mode, kind, blob, size = meta.split()
        match = RECORD_PATH.match(path)
        if kind != "blob" or not match or mode == "120000":
            continue
        found.setdefault(match.group(1), {})[match.group(2)] = TreeFile(match.group(2), blob, int(size))
    return found


def read_blob(repo: Path, blob: str) -> bytes:
    return run(["cat-file", "blob", blob], repo).stdout


def lfs_pointer(data: bytes) -> tuple[str, int] | None:
    match = LFS_POINTER.match(data[:512])
    return (match.group(1).decode(), int(match.group(2))) if match else None


def iter_blobs(repo: Path, blobs: list[str]) -> Iterator[tuple[str, bytes]]:
    """Stream many blobs through one `git cat-file --batch` process."""
    process = subprocess.Popen(["git", "cat-file", "--batch"], cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        for blob in blobs:
            process.stdin.write(blob.encode() + b"\n")
            process.stdin.flush()
            header = process.stdout.readline().split()
            if len(header) < 3:
                raise GitError(f"git 객체를 읽지 못했습니다: {blob}")
            data = process.stdout.read(int(header[2]))
            process.stdout.read(1)
            yield blob, data
    finally:
        process.stdin.close()
        process.wait(timeout=60)


def first_author(repo: Path, commit: str, path: str) -> tuple[str | None, str | None]:
    """Email and commit of the commit that added `path` on the history of `commit`."""
    out = text(["log", "--diff-filter=A", "--format=%H %ae", "-1", commit, "--", path], repo).strip()
    if not out:
        return None, None
    sha, _, email = out.partition(" ")
    return email or None, sha


def keep(repo: Path, record_id: str, commit: str) -> None:
    run(["update-ref", f"refs/records/{record_id}", commit], repo)


def has_lfs() -> bool:
    return shutil.which("git-lfs") is not None


def lfs_remote() -> str:
    """git-lfs needs a URL: a local repository path (tests, a mirror on the same host) becomes file://."""
    value = remote()
    if "://" in value or re.match(r"^[\w.-]+@[\w.-]+:", value):
        return value
    return Path(value).resolve().as_uri()


def lfs_content(repo: Path, record_id: str, path: str, pointer: bytes) -> bytes:
    """Download one LFS object for a record file and return its content."""
    if not has_lfs():
        raise GitError("서버에 git-lfs 가 없어 LFS 파일을 읽을 수 없습니다.")
    run(["lfs", "fetch", lfs_remote(), f"refs/records/{record_id}", "--include", f"records/{record_id}/{path}"],
        repo, timeout=1800)
    return run(["lfs", "smudge", f"records/{record_id}/{path}"], repo, input=pointer, smudge=True).stdout


def has_commit(repo: Path, commit: str) -> bool:
    return run(["cat-file", "-e", f"{commit}^{{commit}}"], repo, check=False).returncode == 0


def ensure_commit(commit: str) -> Path:
    repo = mirror()
    if has_commit(repo, commit):
        return repo
    for refspec in (commit, "+refs/heads/*:refs/remotes/origin/*"):
        run(["fetch", "-q", "--no-tags", remote(), refspec], repo, timeout=1800, check=False)
        if has_commit(repo, commit):
            return repo
    raise GitError(f"커밋 {commit[:12]} 을(를) 저장소에서 찾지 못했습니다. 원격에 push 했는지 확인하세요.")


CODE_PATHS = ("app", "configs", "scripts", "lab", "requirements.txt")


def _code_listing(repo: Path, treeish: str) -> str:
    return text(["ls-tree", treeish, "--", *CODE_PATHS], repo)


def code_fingerprint(commit: str, diff: bytes | None = None) -> str:
    """Hash of the code paths' git trees at `commit`, after applying `diff` (a record's code.diff).
    Two fingerprints are equal exactly when the code the pipeline imports is byte-identical."""
    import tempfile
    repo = ensure_commit(commit)
    if not diff:
        return hashlib.sha256(_code_listing(repo, commit).encode()).hexdigest()
    with tempfile.TemporaryDirectory(prefix="code-", dir=mirror_path().parent / "staging") as directory:
        work = Path(directory) / "tree"
        run(["worktree", "add", "--detach", "-f", "--no-checkout", str(work), commit], repo)
        try:
            run(["read-tree", "HEAD"], work)
            run(["apply", "--cached", "--whitespace=nowarn", "-"], work, input=diff)
            tree = text(["write-tree"], work).strip()
            return hashlib.sha256(_code_listing(work, tree).encode()).hexdigest()
        finally:
            run(["worktree", "remove", "--force", str(work)], repo, check=False)
