"""Experiment records: lab run → records/<id>/ → git commit/push → server sync → list/compare → reproduce → pin."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
from contextlib import redirect_stdout
from pathlib import Path

import pytest
import yaml

from tests.conftest import TEST_CONFIG, write_dataset

COMMIT = "a" * 40
DIFF = "diff --git a/app/x.py b/app/x.py\n--- a/app/x.py\n+++ b/app/x.py\n@@ -1 +1 @@\n-a\n+b\n"
IDENTITY = ["-c", "user.email=agent@example.com", "-c", "user.name=agent"]


def cases():
    return [{"question_id": "q1", "question": "용지가 걸리면 어떻게 하나요?", "gold_pdf_pages": [2]},
            {"question_id": "q2", "question": "무선 LAN 오류 TS-05 는 무엇인가요?", "gold_pdf_pages": [3]}]


def git(cwd, *args):
    return subprocess.run(["git", *IDENTITY, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_team_repo(root: Path, populate=None) -> tuple[Path, Path]:
    """A working clone and its bare remote, like an agent's checkout of the team repository."""
    from app.config import ROOT
    work, remote = root / "work", root / "remote.git"
    work.mkdir(parents=True)
    shutil.copyfile(ROOT / ".gitattributes", work / ".gitattributes")
    (work / "README.md").write_text("team\n")
    if populate:
        populate(work)
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "agent@example.com")
    git(work, "config", "user.name", "agent")
    if shutil.which("git-lfs"):
        git(work, "lfs", "install", "--local")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "init")
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(remote)], check=True)
    git(work, "remote", "add", "origin", str(remote))
    return work, remote


@pytest.fixture()
def lab(lab_env, monkeypatch):
    from app.records import export
    write_dataset(lab_env, cases(), "smoke")
    config = lab_env / "test.yaml"
    config.write_text(yaml.safe_dump(TEST_CONFIG, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(export, "real_code_state", export.code_state, raising=False)
    monkeypatch.setattr(export, "code_state", lambda cwd=None: ({"commit": COMMIT, "branch": "t", "dirty": True}, DIFF))
    monkeypatch.setenv("LAB_AGENT", "claude-code")
    monkeypatch.delenv("RAG_LAB_URL", raising=False)
    work, remote = make_team_repo(lab_env / "git")
    monkeypatch.setenv("RAG_RECORD_GIT_REMOTE", str(remote))
    return lab_env, config, work


def lab_cli(*argv: str) -> dict:
    from app.records.cli import main
    out = io.StringIO()
    with redirect_stdout(out):
        main(list(argv))
    return json.loads(out.getvalue())


def run_record(lab, title="dense baseline", *extra: str) -> Path:
    _, config, work = lab
    return Path(lab_cli("run", "--config", str(config), "--dataset", "smoke", "--title", title,
                        "--out", str(work / "records"), *extra)["path"])


def push(path: Path, *extra: str) -> dict:
    return lab_cli("push", str(path), "--allow-no-lfs", *extra)


def client_for(app_url="http://localhost:8000"):
    from fastapi.testclient import TestClient

    from app.api.main import app
    from app.records.client import LabClient
    client = LabClient(app_url, "")
    client.http = TestClient(app, base_url=app_url + "/api")
    return client


def test_run_writes_a_verifiable_record_with_stage_jsonl(lab):
    from app.records.files import load_manifest, verify
    lab_env = lab[0]
    path = run_record(lab)
    manifest = verify(path)
    assert "agent" not in manifest.dump()
    assert manifest.code.commit == COMMIT and manifest.code.dirty and (path / "code.diff").read_text() == DIFF
    assert manifest.dataset.name == "smoke" and manifest.dataset.cases == 2
    assert (path / "dataset.jsonl").read_bytes() == (lab_env / "data" / "eval" / "smoke.jsonl").read_bytes()
    assert manifest.files["results.jsonl"].rows == 2
    stages = {p for p in manifest.files if p.startswith("stages/")}
    assert {"stages/dense_retrieval.jsonl", "stages/llm_generation.jsonl"} <= stages
    first = json.loads((path / "stages/dense_retrieval.jsonl").read_text().splitlines()[0])
    assert first["question_id"] in {"q1", "q2"} and first["output"] is not None
    assert {"index/chunks.jsonl", "index/vectors.npy", "index/docs.jsonl", "index/index_version.json"} <= set(manifest.files)
    assert manifest.documents and manifest.documents[0].sha256
    assert manifest.metrics["n_questions"] == 2 and "hit@5" in manifest.metrics
    assert load_manifest(path).runnable


def test_verify_rejects_a_changed_file(lab):
    from app.records.files import verify
    path = run_record(lab)
    with (path / "results.jsonl").open("a") as stream:
        stream.write('{"question_id":"forged"}\n')
    with pytest.raises(ValueError, match="results.jsonl"):
        verify(path)


def test_replay_reproduces_the_same_retrieval(lab):
    from app.records.compare import reproduction_verdict
    from app.records.files import load_manifest, read_jsonl_page
    original = run_record(lab)
    replay = Path(lab_cli("run", "--replay", str(original), "--out", str(lab[0] / "replays"))["path"])
    a, b = load_manifest(original), load_manifest(replay)
    assert b.source["reproduction_of"] == a.record_id
    assert b.config_hash == a.config_hash and b.dataset.version == a.dataset.version
    verdict = reproduction_verdict(a.metrics, b.metrics, read_jsonl_page(original / "results.jsonl", 0, 100),
                                   read_jsonl_page(replay / "results.jsonl", 0, 100))
    assert verdict["status"] == "reproduced", verdict["reasons"]


def test_push_commits_only_the_record_and_needs_lfs_or_consent(lab, monkeypatch):
    from app.records import share
    work = lab[2]
    (work / "README.md").write_text("unrelated local edit\n")
    path = run_record(lab)
    with monkeypatch.context() as patched:
        patched.setattr(share.shutil, "which", lambda name: None)  # a machine without git-lfs
        out = io.StringIO()
        with redirect_stdout(out), pytest.raises(SystemExit):
            from app.records.cli import main
            main(["push", str(path)])
        assert "git-lfs" in json.loads(out.getvalue())["error"]
    assert not git(work, "log", "--format=%s", "-1").startswith("Add experiment record")
    result = push(path)
    assert result["committed"] and result["pushed"] and result["branch"] == "main"
    changed = git(work, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert changed and all(name.startswith(f"records/{path.name}/") for name in changed)
    assert git(work, "status", "--porcelain", "README.md")  # unrelated edit stays uncommitted
    assert git(work, "log", "--format=%s", "-1").startswith(f"Add experiment record {path.name}")
    assert push(path)["committed"] is False  # nothing new to commit


def test_push_refuses_a_record_outside_records_dir(lab, tmp_path):
    from app.records.files import RecordWriter
    work = lab[2]
    stray = run_record(lab)
    moved = work / "elsewhere" / stray.name
    moved.parent.mkdir()
    stray.rename(moved)
    with pytest.raises(SystemExit):
        push(moved)
    assert RecordWriter  # imported for the type of directory under test


def test_sync_indexes_pushed_records_from_all_branches(lab):
    work = lab[2]
    first = run_record(lab, "baseline")
    push(first)
    git(work, "switch", "-q", "-c", "agent/top3")
    second = run_record(lab, "top3", "--top-k", "3", "--parent", first.name)
    push(second)
    client = client_for()

    synced = client.sync()
    assert sorted(synced["added"]) == sorted([first.name, second.name]) and synced["branches"] == 2
    assert client.sync()["added"] == []  # idempotent

    listed = client.list(dataset="smoke")
    assert listed["total"] == 2 and listed["records"][0]["record_id"] == second.name
    assert client.list(branch="main")["total"] == 1
    detail = client.show(second.name)
    assert detail["parent"] == first.name and detail["owner"] == "agent@example.com"
    assert detail["branches"] == ["agent/top3"] and detail["source"] == "git"
    assert set(client.show(first.name)["branches"]) == {"main", "agent/top3"}
    assert client.show(first.name)["children"][0]["record_id"] == second.name
    rows = client.rows(second.name, "results.jsonl", limit=1)
    assert rows["rows"] == 2 and len(rows["items"]) == 1 and rows["items"][0]["question_id"]
    stage = client.rows(second.name, "stages/dense_retrieval.jsonl", limit=1)["items"][0]
    assert stage["output"] is not None
    diff = client.compare(first.name, second.name)
    assert diff["same_dataset"] and any("top_k" in key for key in diff["config"])
    vectors = client.http.get(f"/records/{first.name}/files/index/vectors.npy")
    assert vectors.status_code == 200 and vectors.content[:6] == b"\x93NUMPY"


def test_sync_rejects_tampered_or_rewritten_records(lab):
    work = lab[2]
    good, bad = run_record(lab, "good"), run_record(lab, "bad")
    with (bad / "results.jsonl").open("a") as stream:
        stream.write('{"question_id":"forged"}\n')
    push(good)
    git(work, "add", "records")
    git(work, "commit", "-q", "-m", "tampered")
    git(work, "push", "-q", "origin", "main")
    client = client_for()
    synced = client.sync()
    assert synced["added"] == [good.name]
    assert any(p["record_id"] == bad.name and "results.jsonl" in p["problem"] for p in synced["problems"])
    # Rewriting an indexed record on another branch is reported, the indexed one stays.
    git(work, "switch", "-q", "-c", "rewrite")
    manifest = json.loads((good / "record.json").read_text())
    manifest["title"] = "rewritten"
    (good / "record.json").write_text(json.dumps(manifest))
    git(work, "commit", "-q", "-am", "rewrite")
    git(work, "push", "-q", "origin", "rewrite")
    synced = client.sync()
    assert any(p["record_id"] == good.name and p["branch"] == "rewrite" for p in synced["problems"])
    assert client.show(good.name)["title"] == "good"


def test_pin_needs_reproduction_or_a_reason(lab):
    path = run_record(lab)
    push(path)
    client = client_for()
    client.sync()
    refused = client.http.post(f"/records/{path.name}/pin", json={})
    assert refused.status_code == 409
    pinned = client.http.post(f"/records/{path.name}/pin", json={"reason": "Portal 마감 전 수동 확인"})
    assert pinned.status_code == 200 and pinned.json()["pinned_at"]
    assert client.list(pinned=True)["total"] == 1


def code_snapshot(work: Path) -> None:
    from app.config import ROOT
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in ("app", "lab", "scripts", "configs"):
        shutil.copytree(ROOT / name, work / name, ignore=ignore)
    shutil.copyfile(ROOT / "requirements.txt", work / "requirements.txt")


def test_server_reproduces_from_the_record_commit_and_diff(lab_env, monkeypatch):
    from app.records import export
    from app.workers.worker import run_next
    write_dataset(lab_env, cases(), "smoke")
    config = lab_env / "test.yaml"
    config.write_text(yaml.safe_dump(TEST_CONFIG, allow_unicode=True), encoding="utf-8")
    work, remote = make_team_repo(lab_env / "git", code_snapshot)
    monkeypatch.setenv("RAG_RECORD_GIT_REMOTE", str(remote))
    monkeypatch.setenv("LAB_AGENT", "codex")
    (work / "app" / "_repro_marker.py").write_text("MARK = 1\n")
    state = export.code_state(cwd=work)  # the real commit + an uncommitted file as code.diff
    (work / "app" / "_repro_marker.py").unlink()
    assert state[0]["dirty"] and "_repro_marker.py" in state[1]
    monkeypatch.setattr(export, "code_state", lambda cwd=None: state)

    path = run_record((lab_env, config, work))
    push(path)
    client = client_for()
    client.sync()
    queued = client.reproduce(path.name)
    assert queued["status"] == "queued"
    assert client.show(path.name)["reproduction"] == "reproducing"
    assert client.reproduce(path.name).get("existing")  # one active reproduction at a time

    assert run_next("team")
    detail = client.show(path.name)
    attempt = detail["reproductions"][0]
    assert attempt["status"] == "reproduced", attempt.get("error") or attempt["comparison"]["reasons"]
    assert detail["reproduction"] == "reproduced"
    replay = client.show(attempt["result_record_id"])
    assert replay["reproduction_of"] == path.name and replay["source"] == "server"
    assert client.rows(replay["record_id"], "results.jsonl")["rows"] == 2
    assert client.list()["total"] == 1  # reproductions stay out of the default list
    assert client.http.post(f"/records/{path.name}/pin", json={}).status_code == 200


def test_reproduction_fails_cleanly_for_an_unknown_commit(lab):
    from app.workers.worker import run_next
    path = run_record(lab)  # COMMIT does not exist anywhere
    push(path)
    client = client_for()
    client.sync()
    client.reproduce(path.name)
    run_next("team")
    detail = client.show(path.name)
    assert detail["reproduction"] == "failed"
    assert "커밋" in detail["reproductions"][0]["error"]


def test_lfs_pointers_are_verified_by_oid(lab):
    """Index files and stage traces go through Git LFS: the commit holds pointers whose oid is the content
    SHA-256, so the server verifies them without downloading and fetches the content only when read."""
    work = lab[2]
    path = run_record(lab)
    real = (path / "index" / "vectors.npy").read_bytes()
    if shutil.which("git-lfs"):
        push(path)  # real LFS: the pre-push hook uploads objects to the remote
    else:  # no git-lfs here: commit a hand-written pointer, as an LFS client would
        (path / "index" / "vectors.npy").write_text(
            f"version https://git-lfs.github.com/spec/v1\noid sha256:{sha256_file_bytes(real)}\nsize {len(real)}\n")
        git(work, "add", "records")
        git(work, "commit", "-q", "-m", "record with an LFS pointer")
        git(work, "push", "-q", "origin", "main")
    committed = subprocess.run(["git", "show", f"HEAD:records/{path.name}/index/vectors.npy"], cwd=work,
                               capture_output=True).stdout
    assert committed.startswith(b"version https://git-lfs.github.com/spec/v1")
    client = client_for()
    assert client.sync()["added"] == [path.name]
    detail = client.show(path.name)
    assert detail["manifest"]["files"]["index/vectors.npy"]["sha256"] == sha256_file_bytes(real)
    response = client.http.get(f"/records/{path.name}/files/index/vectors.npy")
    if shutil.which("git-lfs"):
        assert response.status_code == 200 and response.content == real
        stage = client.rows(path.name, "stages/dense_retrieval.jsonl", limit=1)["items"][0]
        assert stage["output"] is not None  # stage traces are LFS too
    else:
        assert response.status_code == 409 and "git-lfs" in response.json()["detail"]


def sha256_file_bytes(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()
