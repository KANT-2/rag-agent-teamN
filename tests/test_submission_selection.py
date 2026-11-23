from __future__ import annotations

import hashlib
from dataclasses import replace
from itertools import product

import numpy as np
import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from app.api.auth import SESSION_USER, GoogleAuth, configure_google
from app.api.deps import browser_access
from app.api.routes import submissions
from app.config import OPENAI_API_BASE_URL, get_settings
from app.experiments import workbench
from app.pipeline import offline
from app.storage import api_keys, db
from app.storage.artifacts import read_json, write_json
from app.submission import grading_key, selection
from app.workers import worker
from tests.conftest import make_sample_pdf

COMMIT = "a" * 40
ORIGIN = "https://lab.example.test"
MEMBER = "team@example.test"
OTHER = "another@example.test"
ENDPOINT = "https://team-agent.example.net"


@pytest.fixture()
def control(lab_env, set_env, monkeypatch):
    set_env(RAG_SUBMISSION_BASE_URL=ENDPOINT, OPENAI_API_KEY="index-fixture-key", OPENAI_BASE_URL=OPENAI_API_BASE_URL)
    pdf_dir = get_settings().pdf_dir
    documents = []
    for document in selection.OFFICIAL_DOCUMENTS:
        path = pdf_dir / document.aliases[0]
        make_sample_pdf(path)
        documents.append(replace(document, sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    monkeypatch.setattr(selection, "OFFICIAL_DOCUMENTS", tuple(documents))
    monkeypatch.setattr(selection, "_BY_FILE", {name: doc for doc in documents for name in doc.names})
    monkeypatch.setattr(selection, "_OFFICIAL_DATASETS", tuple(
        selection._official_dataset_version(names) for names in product(*(doc.names for doc in documents))
    ))
    monkeypatch.setattr(grading_key, "grading_key_status", lambda: True)

    def fake_embeddings(texts, _, ctx, trace):
        return np.ones((len(texts), selection.EMBEDDING_DIMENSIONS), np.float32), selection.EMBEDDING_MODEL, {}

    monkeypatch.setattr(offline, "embed_passages_cached", fake_embeddings)
    app = FastAPI()
    configure_google(app, GoogleAuth("id", "secret", "s" * 48, f"{ORIGIN}/api/auth/google/callback",
                                     ORIGIN, frozenset({MEMBER, OTHER}), frozenset()))
    app.state.submission_commit_sha = COMMIT
    app.include_router(submissions.router, prefix="/api", dependencies=[Depends(browser_access)])

    @app.get("/test/login/{owner}")
    def login(owner: str, request: Request):
        request.session[SESSION_USER] = {"sub": owner, "email": owner, "email_verified": True}

    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        yield client


def _work(owner=MEMBER, *, official_model=True):
    work = workbench.create(workbench.WorkRequest(source_file="sample_manual.pdf",
                                                   question="OLD QUESTION", name="manual support"), owner)
    record = workbench.get_record(work["work_id"], owner)
    if official_model:
        configs = record["state"]["configs"]
        configs["embed"] = {"op": "openai", "params": {"model": selection.EMBEDDING_MODEL}}
        configs["generation"] = {"op": "openai", "params": {"model": selection.GENERATION_MODEL}}
        configs["dense"]["step"]["params"]["top_k"] = 24
        configs["bm25"]["step"]["params"]["top_k"] = 13
        configs["fusion"]["top_k"] = 9
        db.get_conn().execute("UPDATE rag_work SET state=? WHERE work_id=?",
                              (db.dumps(record["state"]), work["work_id"]))
    return {"work_id": work["work_id"], "revision": work["revision"]}


def test_browser_controls_pin_only_the_approved_shared_index(control):
    work, other_work = _work(), _work(OTHER)
    path = f"/api/submissions/candidates/{work['work_id']}"
    assert control.get("/api/submissions").status_code == 401
    token = api_keys.issue(MEMBER)["key"]
    assert control.get("/api/submissions", headers={"Authorization": f"Bearer {token}"}).status_code == 403

    control.get(f"/test/login/{MEMBER}")
    listed = control.get("/api/submissions").json()
    assert [item["work_id"] for item in listed["candidates"]] == [work["work_id"]]
    assert listed["active"] is None
    assert control.get(f"/api/submissions/candidates/{other_work['work_id']}").status_code == 404

    initial = control.get(path).json()
    assert initial["can_build_index"] and not initial["eligible"] and not initial["indexes"]
    config = initial["config"]
    assert "OLD QUESTION" not in str(config) and not config["cache"]["enabled"]
    stage = config["retrieval"][0]
    assert [(step["op"], step["params"]["top_k"]) for step in stage["retrievers"]] == [("dense", 24), ("bm25", 13)]
    assert stage["fuse"]["op"] == "rrf" and stage["top_k"] == 9 and config["post"][0]["op"] == "mmr"
    assert control.post("/api/submissions/index", json=work, headers={"Origin": "https://other.example.test"}).status_code == 403
    queued = control.post("/api/submissions/index", json=work)
    assert queued.status_code == 202, queued.text
    assert control.post("/api/submissions/index", json=work).json() == queued.json()
    assert worker.run_next_job()
    job = worker.job_status(queued.json()["job_id"])
    assert job["status"] == "done", job
    version = job["result"]["index_version"]
    index = offline.get_index_row(version)
    manifest = read_json(f"indexes/{version}/manifest.json")
    assert sorted(manifest["documents"]) == sorted(doc.aliases[0] for doc in selection.OFFICIAL_DOCUMENTS)
    assert index["embedding_dim"] == 1536 and index["work_id"] is None

    ready = control.get(path).json()
    assert ready["eligible"] and not ready["can_build_index"] and ready["indexes"][0]["index_version"] == version
    bad_request = {**work, "index_version": version, "revision": 100}
    assert control.post("/api/submissions/activate", json=bad_request).status_code == 409
    request = {**work, "index_version": version}
    activated = control.post("/api/submissions/activate", json=request)
    assert activated.status_code == 201, activated.text
    snapshot = activated.json()
    assert snapshot["can_finish"] and snapshot["commit_sha"] == COMMIT and snapshot["endpoint"] == ENDPOINT
    assert selection.active_submission()["config"] == config
    assert control.post("/api/submissions/activate", json=request).status_code == 409

    db.get_conn().execute("UPDATE rag_work SET state='{}', revision=revision+1 WHERE work_id=?", (work["work_id"],))
    assert selection.active_submission()["config"] == config
    control.get(f"/test/login/{OTHER}")
    assert not control.get("/api/submissions").json()["active"]["can_finish"]
    final_route = f"/api/submissions/{snapshot['submission_id']}/finish"
    assert control.post(final_route, json={"portal_evaluation_completed": True}).status_code == 403
    control.get(f"/test/login/{MEMBER}")
    assert control.post(final_route, json={"portal_evaluation_completed": False}).status_code == 422
    finished = control.post(final_route, json={"portal_evaluation_completed": True})
    assert finished.status_code == 200 and finished.json()["finished_at"]
    assert not finished.json()["can_finish"] and selection.active_submission() is None


def test_rejects_wrong_models_corpus_and_manifest(control, monkeypatch):
    control.get(f"/test/login/{MEMBER}")
    unsuitable = _work(official_model=False)
    wrong = control.get(f"/api/submissions/candidates/{unsuitable['work_id']}").json()
    assert {"generation_model", "embedding_model"} <= {issue["code"] for issue in wrong["issues"]}
    assert control.post("/api/submissions/index", json=unsuitable).status_code == 422
    no_citations = _work()
    record = workbench.get_record(no_citations["work_id"], MEMBER)
    record["state"]["configs"]["validation"] = {"steps": []}
    db.get_conn().execute("UPDATE rag_work SET state=? WHERE work_id=?",
                          (db.dumps(record["state"]), no_citations["work_id"]))
    issue = control.get(f"/api/submissions/candidates/{no_citations['work_id']}").json()
    assert "citations" in {item["code"] for item in issue["issues"]}
    assert control.post("/api/submissions/index", json=no_citations).status_code == 422
    valid = _work()
    path = f"/api/submissions/candidates/{valid['work_id']}"
    second_pdf = get_settings().pdf_dir / selection.OFFICIAL_DOCUMENTS[1].aliases[0]
    data = second_pdf.read_bytes()
    second_pdf.write_bytes(b"not the official PDF")
    wrong = control.get(path).json()
    assert not wrong["can_build_index"] and any(issue["code"] == "index_build" for issue in wrong["issues"])
    assert control.post("/api/submissions/index", json=valid).status_code == 422
    second_pdf.write_bytes(data)
    queued = control.post("/api/submissions/index", json=valid)
    assert queued.status_code == 202, queued.text
    assert worker.run_next_job()
    status = worker.job_status(queued.json()["job_id"])
    assert status["status"] == "done", status
    version = status["result"]["index_version"]
    request = {**valid, "index_version": version}

    monkeypatch.setattr(grading_key, "grading_key_status", lambda: False)
    response = control.post("/api/submissions/activate", json=request)
    assert response.status_code == 422 and "키" in response.json()["detail"]
    monkeypatch.setattr(grading_key, "grading_key_status", lambda: True)

    manifest_path = f"indexes/{version}/manifest.json"
    manifest = read_json(manifest_path)
    index_name = next(iter(manifest["indexes"]))
    manifest["indexes"][index_name]["model"] = "text-embedding-3-large"
    write_json(manifest_path, manifest)
    assert not control.get(path).json()["eligible"]
    assert control.post("/api/submissions/activate", json=request).status_code == 422
    assert selection.active_submission() is None


def test_index_build_tab_key_stays_out_of_job_payload_and_is_removed(control, set_env, monkeypatch):
    control.get(f"/test/login/{MEMBER}")
    work = _work()
    set_env(OPENAI_API_KEY=None)
    assert control.get(f"/api/submissions/candidates/{work['work_id']}").json()["can_build_index"]
    assert control.post("/api/submissions/index", json=work).status_code == 422
    tab_key = "fixture-tab-key"
    headers = {"X-OpenAI-Api-Key": tab_key}
    queued = control.post("/api/submissions/index", json=work, headers=headers)
    assert queued.status_code == 202, queued.text
    first_job = queued.json()["job_id"]
    conn = db.get_conn()
    ciphertext = conn.execute("SELECT credential FROM submission_index_job_credentials WHERE job_id=?",
                              (first_job,)).fetchone()["credential"]
    job = worker.list_jobs()[0]
    assert ciphertext != tab_key and ciphertext not in str(job) and tab_key not in str(job)
    conn.execute("UPDATE jobs SET status='running' WHERE job_id=?", (first_job,))
    worker.recover_stale()
    assert worker.job_status(first_job)["status"] == "failed" and selection.index_job_key(first_job) is None

    def verify_key(texts, _, context, trace):
        assert context.openai_api_key == tab_key
        return np.ones((len(texts), selection.EMBEDDING_DIMENSIONS), np.float32), selection.EMBEDDING_MODEL, {}

    monkeypatch.setattr(offline, "embed_passages_cached", verify_key)
    queued = control.post("/api/submissions/index", json=work, headers=headers)
    assert queued.status_code == 202, queued.text
    second_job = queued.json()["job_id"]
    assert worker.run_next_job()
    assert worker.job_status(second_job)["status"] == "done"
    assert conn.execute("SELECT COUNT(*) FROM submission_index_job_credentials").fetchone()[0] == 0


@pytest.mark.parametrize("address", [
    "http://agent.example.net", "https://agent.example.net/agent/invoke", "https://127.0.0.2",
    "https://0.0.0.0", "https://agent.localhost", "https://agent.example.net:5432", "https://agent.example.net?token=x",
])
def test_unsupported_portal_addresses_are_not_shown_as_ready(control, set_env, address):
    work = _work()
    set_env(RAG_SUBMISSION_BASE_URL=address)
    control.get(f"/test/login/{MEMBER}")
    candidate = control.get(f"/api/submissions/candidates/{work['work_id']}").json()
    assert any(issue["code"] == "deployment" for issue in candidate["issues"])
