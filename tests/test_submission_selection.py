from __future__ import annotations

from sqlalchemy import func, select
from app.storage.models import Job

import hashlib
from dataclasses import replace

import numpy as np
import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from app.accounts import AccountPolicy
from app.api.auth import SESSION_USER, GoogleAuth, configure_google
from app.api.deps import browser_access
from app.api.routes import submissions
from app.config import OPENAI_API_BASE_URL, get_settings
from app.experiments.workbench import records
from app.pipeline import offline
from app.storage import api_keys, db
from app.storage.artifacts import read_json, write_json
from app.submission import grading_key, selection
from app.workers import queue, worker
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
    monkeypatch.setattr(grading_key, "grading_key_status", lambda: True)

    def fake_embeddings(texts, _, ctx, trace):
        return np.ones((len(texts), selection.EMBEDDING_DIMENSIONS), np.float32), selection.EMBEDDING_MODEL, {}

    monkeypatch.setattr(offline, "embed_passages_cached", fake_embeddings)
    app = FastAPI()
    configure_google(app, GoogleAuth("id", "secret", "s" * 48, f"{ORIGIN}/api/auth/google/callback",
                                     ORIGIN, AccountPolicy(True, frozenset({MEMBER, OTHER}), frozenset())))
    app.state.submission_commit_sha = COMMIT
    app.include_router(submissions.router, prefix="/api", dependencies=[Depends(browser_access)])

    @app.get("/test/login/{owner}")
    def login(owner: str, request: Request):
        request.session[SESSION_USER] = {"sub": owner, "email": owner, "email_verified": True}

    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        yield client


def _work(owner=MEMBER, *, official_model=True, source_files=None):
    work = records.create(records.WorkRequest(source_files=source_files or ["sample_manual.pdf"],
                                              question="OLD QUESTION", name="manual support"), owner)
    if official_model:
        configs = records.get_record(work["work_id"], owner)["state"]["configs"]
        configs["embed"] = {"op": "openai", "params": {"model": selection.EMBEDDING_MODEL}}
        configs["generation"] = {"op": "openai", "params": {"model": selection.GENERATION_MODEL}}
        configs["dense"]["step"]["params"]["top_k"] = 24
        configs["bm25"]["step"]["params"]["top_k"] = 13
        configs["fusion"]["top_k"] = 9
        for stage in ("embed", "generation", "dense", "bm25", "fusion"):
            work = _configure(work, owner, stage, configs[stage])
    return {"work_id": work["work_id"], "revision": work["revision"]}


def _configure(work: dict, owner: str, stage: str, config: dict) -> dict:
    request = records.StageConfigRequest(revision=work["revision"], config=config)
    return records.apply_stage_config(work["work_id"], owner, stage, request)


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
    assert not initial["can_build_index"] and not initial["eligible"] and not initial["indexes"]
    config = initial["config"]
    assert "OLD QUESTION" not in str(config) and not config["cache"]["enabled"]
    stage = config["retrieval"][0]
    assert [(step["op"], step["params"]["top_k"]) for step in stage["retrievers"]] == [("dense", 24), ("bm25", 13)]
    assert stage["fuse"]["op"] == "rrf" and stage["top_k"] == 9 and config["post"][0]["op"] == "mmr"
    assert control.post("/api/submissions/index", json=work, headers={"Origin": "https://other.example.test"}).status_code == 403
    queued = control.post("/api/submissions/index", json=work)
    assert queued.status_code == 202, queued.text
    assert control.post("/api/submissions/index", json=work).json() == queued.json()
    assert worker.run_next()
    job = queue.get(queued.json()["job_id"], kinds=queue.TEAM_KINDS)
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

    _configure(work, MEMBER, "generation", {"op": "mock", "params": {"model": "mock"}})  # 활성 제출 뒤에 설정을 바꿔도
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
    assert {"generation_model", "embedding_model"} <= {issue["code"] for issue in wrong["warnings"]}
    assert control.post("/api/submissions/index", json=unsuitable).status_code == 422
    no_citations = _work()
    configured = _configure(no_citations, MEMBER, "validation", {"steps": []})
    no_citations = {"work_id": configured["work_id"], "revision": configured["revision"]}
    issue = control.get(f"/api/submissions/candidates/{no_citations['work_id']}").json()
    assert "citations" in {item["code"] for item in issue["warnings"]}
    assert control.post("/api/submissions/index", json=no_citations).status_code == 422
    valid = _work()
    path = f"/api/submissions/candidates/{valid['work_id']}"
    second_pdf = get_settings().pdf_dir / selection.OFFICIAL_DOCUMENTS[1].aliases[0]
    data = second_pdf.read_bytes()
    second_pdf.write_bytes(b"not the official PDF")
    wrong = control.get(path).json()
    assert not wrong["can_build_index"] and any(issue["code"] == "index" for issue in wrong["issues"])
    assert control.post("/api/submissions/index", json=valid).status_code == 422
    second_pdf.write_bytes(data)
    queued = control.post("/api/submissions/index", json=valid)
    assert queued.status_code == 202, queued.text
    assert worker.run_next()
    status = queue.get(queued.json()["job_id"], kinds=queue.TEAM_KINDS)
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
    assert not control.get(f"/api/submissions/candidates/{work['work_id']}").json()["can_build_index"]
    assert control.post("/api/submissions/index", json=work).status_code == 422
    tab_key = "fixture-tab-key"
    headers = {"X-OpenAI-Api-Key": tab_key}
    queued = control.post("/api/submissions/index", json=work, headers=headers)
    assert queued.status_code == 202, queued.text
    first_job = queued.json()["job_id"]
    ciphertext = db.scalar(select(Job.credential).where(Job.job_id == first_job))
    job = queue.list_team()[0]
    assert ciphertext != tab_key and ciphertext not in str(job) and tab_key not in str(job)
    with queue.claim(**worker.LANES["team"]) as claimed:  # 맡은 Worker 가 실행하지 못하고 사라졌다
        assert claimed["job_id"] == first_job
    worker.recover_stale()
    assert queue.get(first_job, kinds=queue.TEAM_KINDS)["status"] == "failed"
    assert db.scalar(select(Job.credential).where(Job.job_id == first_job)) is None

    def verify_key(texts, _, context, trace):
        assert context.openai_api_key == tab_key
        return np.ones((len(texts), selection.EMBEDDING_DIMENSIONS), np.float32), selection.EMBEDDING_MODEL, {}

    monkeypatch.setattr(offline, "embed_passages_cached", verify_key)
    queued = control.post("/api/submissions/index", json=work, headers=headers)
    assert queued.status_code == 202, queued.text
    second_job = queued.json()["job_id"]
    assert worker.run_next()
    assert queue.get(second_job, kinds=queue.TEAM_KINDS)["status"] == "done"
    assert db.scalar(select(func.count()).select_from(Job).where(Job.credential.is_not(None))) == 0


def test_four_document_private_work_is_submittable_with_warnings_without_rebuilding(control, monkeypatch):
    from sqlalchemy import update
    from app.experiments.workbench import steps
    from app.storage.models import IndexVersionRecord

    control.get(f"/test/login/{MEMBER}")
    extra = ["QSG-INKJET-CVT830.pdf", "QSG-LASER-CVL2480.pdf"]
    for name in extra:
        make_sample_pdf(get_settings().pdf_dir / name)
    filenames = [doc.aliases[0] for doc in selection.OFFICIAL_DOCUMENTS] + extra
    work = _work(source_files=filenames)
    for stage in ("parse", "chunking", "embed"):
        saved = records.get_record(work["work_id"], MEMBER)
        result = steps.run(work["work_id"], MEMBER, stage,
                           steps.StepRequest(revision=work["revision"], config=saved["state"]["configs"][stage]), None)
        work = {"work_id": work["work_id"], "revision": result["work"]["revision"]}
    # Policy differences are warnings even though index integrity is required.
    configured = _configure(work, MEMBER, "generation", {"op": "openai", "params": {"model": "other-model"}})
    work["revision"] = configured["revision"]
    configured = _configure(work, MEMBER, "validation", {"steps": []})
    work["revision"] = configured["revision"]
    old_job = queue.enqueue(selection.INDEX_JOB, {**work, "config_yaml": "unused"}, MEMBER)
    db.execute(update(Job).where(Job.job_id == old_job["job_id"]).values(status="failed", error="PDF 25쪽의 분석 결과가 없습니다."))

    def unexpected(*args, **kwargs):
        pytest.fail("제출 준비나 활성화에서 색인을 다시 빌드했습니다.")

    monkeypatch.setattr(selection, "build_index", unexpected)
    monkeypatch.setattr(offline, "parse_document", unexpected)
    monkeypatch.setattr(offline, "embed_index", unexpected)
    before = db.scalar(select(func.count()).select_from(IndexVersionRecord))
    jobs = db.scalar(select(func.count()).select_from(Job))
    candidate = control.get(f"/api/submissions/candidates/{work['work_id']}").json()
    assert candidate["eligible"] and not candidate["issues"]
    assert {"generation_model", "citations"} <= {warning["code"] for warning in candidate["warnings"]}
    assert not candidate["can_build_index"] and candidate["index_job"] is None
    selected = candidate["indexes"][0]
    assert selected["scope"] == "work" and set(selected["documents"]) == set(filenames)
    assert "additional_documents" in {warning["code"] for warning in selected["warnings"]}
    version = selected["index_version"]
    assert offline.get_index_row(version)["work_id"] == work["work_id"]
    # A different account cannot use this private index as its submission.
    control.get(f"/test/login/{OTHER}")
    other = _work(OTHER, source_files=filenames)
    assert control.post("/api/submissions/activate", json={**other, "index_version": version}).status_code == 422
    control.get(f"/test/login/{MEMBER}")
    response = control.post("/api/submissions/activate", json={**work, "index_version": version})
    assert response.status_code == 201, response.text
    assert response.json()["index_version"] == version
    assert offline.get_index_row(version)["work_id"] == work["work_id"]
    assert db.scalar(select(func.count()).select_from(IndexVersionRecord)) == before
    assert db.scalar(select(func.count()).select_from(Job)) == jobs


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
