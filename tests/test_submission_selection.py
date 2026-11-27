"""Submission from a pinned record: same code (git tree), the record's own index, lock, finish."""
from __future__ import annotations

import hashlib
import subprocess
from dataclasses import replace

import numpy as np
import pytest
import yaml
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from app.accounts import AccountPolicy
from app.api.auth import SESSION_USER, GoogleAuth, configure_google
from app.api.deps import browser_access
from app.api.routes import records as record_routes
from app.api.routes import submissions
from app.config import OPENAI_API_BASE_URL, get_settings
from app.pipeline import offline
from app.storage import api_keys
from app.submission import grading_key, selection
from app.workers import queue, worker
from tests.conftest import TEST_CONFIG, make_sample_pdf
from tests.test_records import git, lab_cli, make_team_repo

ORIGIN = "https://lab.example.test"
MEMBER = "team@example.test"
OTHER = "another@example.test"
ENDPOINT = "https://team-agent.example.net"


def official_config(generation_model=None):
    config = yaml.safe_load(yaml.safe_dump(TEST_CONFIG))
    config["indexes"][0]["embedder"] = {"op": "openai", "params": {"model": selection.EMBEDDING_MODEL}}
    config["generation"] = {"op": "openai", "params": {"model": generation_model or selection.GENERATION_MODEL}}
    config["validation"] = [{"op": "citations"}]
    return config


@pytest.fixture()
def team(lab_env, set_env, monkeypatch, tmp_path):
    """Agent side: run a record against the official PDFs and push it. Then switch to a fresh server DB."""
    from app.records import export
    set_env(RAG_SUBMISSION_BASE_URL=ENDPOINT, OPENAI_API_KEY="index-fixture-key", OPENAI_BASE_URL=OPENAI_API_BASE_URL)
    pdf_dir = get_settings().pdf_dir
    (pdf_dir / "sample_manual.pdf").unlink()
    documents = []
    for document in selection.OFFICIAL_DOCUMENTS:
        path = pdf_dir / document.aliases[0]
        make_sample_pdf(path)
        documents.append(replace(document, sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    monkeypatch.setattr(selection, "OFFICIAL_DOCUMENTS", tuple(documents))
    monkeypatch.setattr(grading_key, "grading_key_status", lambda: True)
    from app.core.embedding.embedders import OpenAIEmbedder
    monkeypatch.setattr(OpenAIEmbedder, "_call", lambda self, texts: np.ones((len(texts), selection.EMBEDDING_DIMENSIONS), np.float32))
    monkeypatch.setattr(offline, "embed_passages_cached", lambda texts, _, ctx, trace: (
        np.ones((len(texts), selection.EMBEDDING_DIMENSIONS), np.float32), selection.EMBEDDING_MODEL, {}))

    def code(work):
        (work / "app").mkdir()
        (work / "app" / "pipeline.py").write_text("VERSION = 1\n")
    work, remote = make_team_repo(tmp_path / "git", code)
    monkeypatch.setenv("RAG_RECORD_GIT_REMOTE", str(remote))
    monkeypatch.setenv("LAB_AGENT", "claude-code")
    commit = git(work, "rev-parse", "HEAD")
    monkeypatch.setattr(export, "code_state", lambda cwd=None: ({"commit": commit, "branch": "main", "dirty": False}, ""))
    (lab_env / "data" / "eval" / "smoke.jsonl").write_text(
        '{"question_id":"q1","question":"용지가 걸리면?","gold_source_file":"%s","gold_pdf_pages":[2]}\n'
        % selection.OFFICIAL_DOCUMENTS[0].aliases[0], encoding="utf-8")

    def record(title="official", generation_model=None):
        config = tmp_path / f"{title}.yaml"
        config.write_text(yaml.safe_dump(official_config(generation_model), allow_unicode=True), encoding="utf-8")
        out = lab_cli("run", "--config", str(config), "--dataset", "smoke", "--title", title, "--no-generate",
                      "--out", str(work / "records"))
        lab_cli("push", out["path"], "--allow-no-lfs")
        return out["record_id"]

    first, other = record(), record("other model", "gpt-other")
    # The submission server is another machine: a fresh DB and artifact store, same PDFs.
    set_env(RAG_DB_PATH=str(tmp_path / "server" / "lab.sqlite3"), RAG_ARTIFACT_DIR=str(tmp_path / "server"))
    from app.pipeline import index_store
    index_store.clear_caches()
    return {"work": work, "commit": commit, "record": first, "other": other}


@pytest.fixture()
def control(team):
    app = FastAPI()
    configure_google(app, GoogleAuth("id", "secret", "s" * 48, f"{ORIGIN}/api/auth/google/callback",
                                     ORIGIN, AccountPolicy(True, frozenset({MEMBER, OTHER}), frozenset())))
    app.state.submission_commit_sha = team["commit"]
    app.include_router(submissions.router, prefix="/api", dependencies=[Depends(browser_access)])
    app.include_router(record_routes.router, prefix="/api")

    @app.get("/test/login/{owner}")
    def login(owner: str, request: Request):
        request.session[SESSION_USER] = {"sub": owner, "email": owner, "email_verified": True}

    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.get(f"/test/login/{MEMBER}")
        assert client.post("/api/records/sync").status_code == 200
        client.app_state = app.state
        yield client


def test_pinned_record_is_submitted_with_its_own_index_and_code(control, team, monkeypatch):
    record = team["record"]
    path = f"/api/submissions/candidates/{record}"
    assert control.get(path).status_code == 409  # not pinned yet
    assert control.post(f"/api/records/{record}/pin", json={"reason": "Portal 일정"}).status_code == 200
    token = api_keys.issue(MEMBER)["key"]
    assert control.get("/api/submissions", headers={"Authorization": f"Bearer {token}"}).status_code == 403

    listed = control.get("/api/submissions").json()
    assert [item["record_id"] for item in listed["candidates"]] == [record] and listed["active"] is None
    initial = control.get(path).json()
    assert {i["code"] for i in initial["issues"]} == {"index"} and initial["can_build_index"]
    assert "reproduction" in {w["code"] for w in initial["warnings"]}
    assert not initial["config"]["cache"]["enabled"]

    def unexpected(*args, **kwargs):
        pytest.fail("기록의 색인을 설치하지 않고 다시 임베딩했습니다.")
    monkeypatch.setattr(offline, "embed_passages_cached", unexpected)
    queued = control.post("/api/submissions/index", json={"record_id": record})
    assert queued.status_code == 202, queued.text
    assert control.post("/api/submissions/index", json={"record_id": record}).json() == queued.json()
    assert worker.run_next()
    job = queue.get(queued.json()["job_id"], kinds=queue.TEAM_KINDS)
    assert job["status"] == "done", job
    assert job["result"]["installed"]

    ready = control.get(path).json()
    assert ready["eligible"], ready["issues"]
    index = ready["indexes"][0]
    manifest = control.get(f"/api/records/{record}").json()["manifest"]
    assert index["index_version"] == manifest["index"]["index_version"] and index["scope"] == "record"
    assert not index["warnings"]  # the two official manuals
    activated = control.post("/api/submissions/activate", json={"record_id": record, "index_version": index["index_version"]})
    assert activated.status_code == 201, activated.text
    snapshot = activated.json()
    assert snapshot["commit_sha"] == team["commit"] and snapshot["record_id"] == record and snapshot["endpoint"] == ENDPOINT
    assert selection.active_submission()["config_hash"] == manifest["config_hash"]
    assert control.post("/api/submissions/activate", json={"record_id": record, "index_version": index["index_version"]}).status_code == 409

    control.get(f"/test/login/{OTHER}")
    final_route = f"/api/submissions/{snapshot['submission_id']}/finish"
    assert control.post(final_route, json={"portal_evaluation_completed": True}).status_code == 403
    control.get(f"/test/login/{MEMBER}")
    finished = control.post(final_route, json={"portal_evaluation_completed": True})
    assert finished.status_code == 200 and finished.json()["finished_at"] and selection.active_submission() is None


def test_deployed_code_must_be_the_record_code(control, team):
    record = team["record"]
    control.post(f"/api/records/{record}/pin", json={"reason": "check"})
    work = team["work"]
    (work / "app" / "pipeline.py").write_text("VERSION = 2\n")
    git(work, "commit", "-q", "-am", "change code")
    git(work, "push", "-q", "origin", "main")
    control.app_state.submission_commit_sha = git(work, "rev-parse", "HEAD")
    candidate = control.get(f"/api/submissions/candidates/{record}").json()
    assert any(i["code"] == "code" and "다릅니다" in i["message"] for i in candidate["issues"])
    # A docs-only commit on top keeps the same code: still submittable code-wise.
    (work / "app" / "pipeline.py").write_text("VERSION = 1\n")
    (work / "README.md").write_text("docs\n")
    git(work, "commit", "-q", "-am", "revert code, edit docs")
    git(work, "push", "-q", "origin", "main")
    control.app_state.submission_commit_sha = git(work, "rev-parse", "HEAD")
    candidate = control.get(f"/api/submissions/candidates/{record}").json()
    assert not any(i["code"] == "code" for i in candidate["issues"])


def test_model_differences_are_warnings(control, team):
    other = team["other"]
    control.post(f"/api/records/{other}/pin", json={"reason": "모델 비교"})
    candidate = control.get(f"/api/submissions/candidates/{other}").json()
    assert "generation_model" in {w["code"] for w in candidate["warnings"]}
    assert "generation_model" not in {i["code"] for i in candidate["issues"]}


@pytest.mark.parametrize("address", [
    "http://agent.example.net", "https://agent.example.net/agent/invoke", "https://127.0.0.2",
    "https://0.0.0.0", "https://agent.localhost", "https://agent.example.net:5432", "https://agent.example.net?token=x",
])
def test_unsupported_portal_addresses_are_not_shown_as_ready(control, team, set_env, address):
    control.post(f"/api/records/{team['record']}/pin", json={"reason": "x"})
    set_env(RAG_SUBMISSION_BASE_URL=address)
    candidate = control.get(f"/api/submissions/candidates/{team['record']}").json()
    assert any(issue["code"] == "deployment" for issue in candidate["issues"])


def test_git_helper_is_available():
    assert subprocess.run(["git", "--version"], capture_output=True).returncode == 0
