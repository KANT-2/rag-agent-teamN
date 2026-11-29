"""Personal credentials cross the real API/queue/runner boundary without live provider calls."""
import json
import io
import os

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import write_dataset

ORIGIN = "https://lab.example.test"
SAVED = {"Origin": ORIGIN, "X-Use-Saved-OpenAI-Key": "1"}
KEY_A = "sk-fake-account-a-only"
KEY_B = "sk-fake-account-b-only"


@pytest.fixture
def personal_clients(lab_env, set_env):
    from app.api.auth import SESSION_USER
    from app.api.main import create_app
    set_env(OPENAI_API_KEY=None, OPENAI_BASE_URL="https://untrusted-proxy.example/v1",
            RAG_GRADING_OPENAI_API_KEY="sk-fake-grading-must-not-be-used",
            GOOGLE_OAUTH_ENABLED="1", GOOGLE_OAUTH_CLIENT_ID="testing", GOOGLE_OAUTH_CLIENT_SECRET="testing",
            GOOGLE_OAUTH_SESSION_SECRET="s" * 48,
            GOOGLE_OAUTH_ALLOWED_EMAILS="a@example.test,b@example.test",
            GOOGLE_OAUTH_REDIRECT_URI=ORIGIN + "/api/auth/google/callback")
    app = create_app(serve_web=False)

    @app.get("/test/login/{account}")
    def login(account: str, request: Request):
        request.session[SESSION_USER] = {"sub": "google-" + account, "email": account + "@example.test",
                                         "email_verified": True}

    with TestClient(app, base_url=ORIGIN) as a, TestClient(app, base_url=ORIGIN) as b:
        a.get("/test/login/a")
        b.get("/test/login/b")
        assert a.put("/api/personal-openai-key", json={"key": KEY_A}, headers=SAVED).is_success
        assert b.put("/api/personal-openai-key", json={"key": KEY_B}, headers=SAVED).is_success
        yield a, b


@pytest.fixture
def fake_provider(monkeypatch):
    from app.core import http
    from app.records import export
    from app.submission import selection
    from app import config
    calls = []

    def respond(request):
        assert request.url.host == "api.openai.com" and request.url.scheme == "https"
        assert request.url.path in {"/v1/embeddings", "/v1/chat/completions"}
        body = json.loads(request.content)
        key = request.headers["Authorization"].removeprefix("Bearer ")
        calls.append({"key": key, "path": request.url.path, "body": body})
        assert key in {KEY_A, KEY_B, "sk-fake-direct-override"}
        if request.url.path.endswith("/embeddings"):
            data = [{"index": n, "embedding": [1.0] + [0.0] * 63} for n, _ in enumerate(body["input"])]
            return httpx.Response(200, json={"model": body["model"], "data": data, "usage": {"total_tokens": 9}})
        return httpx.Response(200, json={"model": body["model"], "choices": [{"finish_reason": "stop",
             "message": {"content": "후면 커버를 엽니다. [C1]"}}],
             "usage": {"prompt_tokens": 9, "completion_tokens": 4}})

    with httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=False) as client:
        monkeypatch.setattr(http, "get_http_client", lambda: client)
        monkeypatch.setattr(export, "code_state", lambda: ({"commit": "a" * 40, "dirty": False}, ""))
        monkeypatch.setattr(config, "git_commit_sha", lambda: "a" * 40)
        # Provenance rejection has its own tests. This fixture exercises credential flow past that gate.
        monkeypatch.setattr(selection, "code_issue", lambda *_: None)
        yield calls


def openai_body(lab_env, test_cfg):
    from app.config import PipelineConfig
    cfg = test_cfg.model_dump()
    cfg["indexes"][0]["embedder"] = {"op": "openai", "params": {"model": "text-embedding-3-small", "dim": 64,
        "base_url": "https://caller-wants-to-steal.example/v1", "api_key": "ignored-untrusted-config-key"}}
    cfg["generation"] = {"op": "openai", "params": {"model": "test-model",
        "base_url": "https://caller-wants-to-steal.example/v1"}}
    cfg["cache"]["index"] = "write"  # Both accounts must actually construct an index in this test.
    cfg["cache"]["query_embedding"] = "write"  # Exercise the requester’s provider on a real question on each replay.
    write_dataset(lab_env, [{"question_id": "q1", "question": "용지 걸림", "gold_pdf_pages": [2]}], "personal_dev")
    return {"config_yaml": PipelineConfig.model_validate(cfg).to_yaml(), "dataset": "personal_dev",
            "title": "개인 서버 실험", "generate": True}


def test_two_accounts_run_and_reproduce_with_their_own_keys(personal_clients, fake_provider, lab_env, test_cfg):
    from app.config import get_settings
    from app.records import execution, store
    from app.replays.store import ingest_local
    from app.storage import db
    from app.storage.models import Job
    from app.workers import queue, worker
    a, b = personal_clients
    body = openai_body(lab_env, test_cfg)
    jobs = [client.post("/api/replays/run", json=body, headers=SAVED).json() for client in (a, b)]
    assert all(job.get("job_id") for job in jobs), jobs
    assert [queue.credential(job["job_id"]) for job in jobs] == [KEY_A, KEY_B]
    assert get_settings().openai_api_key is None and "OPENAI_API_KEY" not in os.environ
    # Accepted work uses its encrypted snapshot, even after saving a replacement or deleting the saved key.
    assert a.delete("/api/personal-openai-key", headers=SAVED).status_code == 204
    missing = a.post("/api/replays/run", json=body, headers=SAVED)
    assert missing.status_code == 422 and KEY_A not in missing.text
    assert b.get("/api/replays/runs/" + jobs[0]["job_id"]).status_code == 404
    for job, expected in zip(jobs, (KEY_A, KEY_B)):
        before = len(fake_provider)
        assert worker.run_next()
        done = queue.get(job["job_id"])
        assert done["status"] == "done", done["error"]
        assert {call["key"] for call in fake_provider[before:]} == {expected}
        assert {call["path"] for call in fake_provider[before:]} == {"/v1/embeddings", "/v1/chat/completions"}
        assert queue.credential(job["job_id"]) is None
    original_job = jobs[0]["job_id"]
    result = queue.get(original_job)["result"]
    root = execution.directory(original_job) / "assets"
    manifest = ingest_local(root, result["replay_id"], "a@example.test")
    record_id = manifest.record_id
    assert a.get(f"/api/replays/{record_id}/reproduction-plan").json()["requires_openai"] is True
    assert a.put("/api/personal-openai-key", json={"key": KEY_A}, headers=SAVED).is_success
    reproductions = [client.post(f"/api/replays/{record_id}/reproduce", json={}, headers=SAVED).json() for client in (a, b)]
    assert reproductions[0]["job_id"] != reproductions[1]["job_id"]
    assert a.post(f"/api/replays/{record_id}/reproduce", json={}, headers=SAVED).json()["job_id"] == reproductions[0]["job_id"]
    assert b.post(f"/api/replays/{record_id}/reproduce", json={}, headers=SAVED).json()["job_id"] == reproductions[1]["job_id"]
    for n, (reproduction, expected) in enumerate(zip(reproductions, (KEY_A, KEY_B))):
        before = len(fake_provider)
        assert worker.run_next()
        job = queue.get(reproduction["job_id"])
        assert job["status"] == "done", job["error"]
        # Corpus vectors restore from immutable assets. Only a real question needs an embedding call.
        calls = fake_provider[before:]
        assert {call["key"] for call in calls} == {expected}
        assert [c["body"]["input"] for c in calls if c["path"].endswith("/embeddings")] == [["용지 걸림"]]
        assert store.get_record(record_id)["reproduction"] == ("reproducing" if n == 0 else job["result"]["status"])
        assert queue.credential(reproduction["job_id"]) is None
    persisted = json.dumps(db.rows(select(Job.payload, Job.result, Job.progress, Job.execution, Job.error)), ensure_ascii=False)
    assert all(secret not in persisted for secret in (KEY_A, KEY_B))
    for path in (lab_env / "artifacts").rglob("*"):
        if path.is_file():
            contents = path.read_bytes()
            assert KEY_A.encode() not in contents and KEY_B.encode() not in contents, path
    assert get_settings().openai_api_key is None and "OPENAI_API_KEY" not in os.environ


def test_missing_personal_key_does_not_use_server_or_grading_key(personal_clients, fake_provider, lab_env, test_cfg, set_env):
    from app.workers import queue
    a, _ = personal_clients
    body = openai_body(lab_env, test_cfg)
    set_env(OPENAI_API_KEY="sk-fake-server-must-not-be-used")
    response = a.post("/api/replays/run", json=body, headers={"Origin": ORIGIN})
    assert response.status_code == 422 and "본인" in response.text
    assert not queue.list_team() and not fake_provider
    direct = a.post("/api/replays/run", json=body,
                    headers={**SAVED, "X-OpenAI-API-Key": "sk-fake-direct-override"})
    assert direct.status_code == 202
    assert queue.credential(direct.json()["job_id"]) == "sk-fake-direct-override"


def test_offline_run_and_prebuilt_sparse_search_need_no_personal_key(lab_env, test_cfg):
    from app.config import PipelineConfig
    from app.records.execution_keys import requires_openai
    assert not requires_openai(test_cfg, False)
    cfg = test_cfg.model_dump()
    cfg["indexes"][0]["embedder"] = {"op": "openai", "params": {"dim": 64}}
    cfg["retrieval"][0]["retrievers"] = [{"op": "bm25", "params": {"index": "chunk"}}]
    cfg = PipelineConfig.model_validate(cfg)
    assert requires_openai(cfg, False) and not requires_openai(cfg, False, prebuilt=True)


def test_cancelled_queued_snapshot_is_never_sent_and_errors_are_redacted(lab_env, caplog):
    from app.workers import queue
    job = queue.enqueue(queue.RUN_RECORD, {}, "a@example.test", key=KEY_A)
    queue.cancel(job["job_id"], owner="a@example.test")
    assert queue.credential(job["job_id"]) is None
    with queue.claim(job_id=job["job_id"]) as claimed:
        assert claimed is None
    job = queue.enqueue(queue.RUN_RECORD, {}, "a@example.test", key=KEY_A)
    def fail(job, key, progress):
        raise RuntimeError("provider accidentally echoed " + key)
    with queue.claim(job_id=job["job_id"]) as claimed:
        queue.run(claimed, fail)
    assert queue.get(job["job_id"])["status"] == "failed"
    assert queue.credential(job["job_id"]) is None
    assert KEY_A not in queue.get(job["job_id"])["error"] and KEY_A not in caplog.text


def test_cli_selects_saved_key_only_for_provider_calls(test_cfg):
    from app.config import PipelineConfig
    from app.records.client import LabClient
    seen = []
    def respond(request):
        seen.append(request)
        return httpx.Response(200, json={"requires_openai": True} if request.method == "GET" else {"job_id": "job_test"})
    cfg = test_cfg.model_dump()
    cfg["generation"] = {"op": "openai", "params": {"model": "test-model"}}
    cfg = PipelineConfig.model_validate(cfg)
    client = LabClient("https://lab.example.test", transport=httpx.MockTransport(respond))
    with client.http:
        client.run({"config_yaml": cfg.to_yaml(), "generate": True})
        assert seen[-1].headers["X-Use-Saved-OpenAI-Key"] == "1"
        client.run({"config_yaml": cfg.to_yaml(), "generate": False})
        assert "X-Use-Saved-OpenAI-Key" not in seen[-1].headers
        client.reproduce("a" * 64)
        assert seen[-1].headers["X-Use-Saved-OpenAI-Key"] == "1"
        client.reproduce("a" * 64, openai_api_key=KEY_A)
        assert seen[-1].headers["X-OpenAI-API-Key"] == KEY_A and "X-Use-Saved-OpenAI-Key" not in seen[-1].headers


def test_legacy_reproduction_subprocess_does_not_inherit_server_provider_credentials(lab_env, set_env, monkeypatch):
    from app.records import reproduce
    from app.config import OPENAI_API_BASE_URL
    set_env(OPENAI_API_KEY="sk-fake-server-must-not-be-used", OPENAI_BASE_URL="https://server-proxy.example/v1",
            OPENAI_ORGANIZATION="other-account", OPENAI_PROJECT="other-project")
    captured = []
    class Finished:
        returncode = 0
        stdout = io.StringIO('{"path":"result"}')
        def poll(self):
            return 0
    def start(*args, **kwargs):
        captured.append(kwargs["env"])
        return Finished()
    monkeypatch.setattr(reproduce.subprocess, "Popen", start)
    for key in (KEY_A, None):
        Finished.stdout = io.StringIO('{"path":"result"}')
        reproduce.run_replay(lab_env, lab_env, lab_env, key)
        env = captured[-1]
        assert "OPENAI_ORGANIZATION" not in env and "OPENAI_PROJECT" not in env
        assert "RAG_GRADING_OPENAI_API_KEY" not in env and env["RAG_SKIP_DOTENV"] == "1"
        if key:
            assert env["OPENAI_API_KEY"] == key and env["OPENAI_BASE_URL"] == OPENAI_API_BASE_URL
        else:
            assert "OPENAI_API_KEY" not in env and "OPENAI_BASE_URL" not in env
    assert os.environ["OPENAI_API_KEY"] == "sk-fake-server-must-not-be-used"


def test_provider_retry_keeps_the_same_personal_key_without_recording_it(monkeypatch):
    from app.core import http
    from app.core.embedding.embedders import OpenAIEmbedder
    import time
    from types import SimpleNamespace
    keys = []
    def respond(request):
        keys.append(request.headers["Authorization"])
        if len(keys) == 1:
            return httpx.Response(429, json={"error": "temporary"})
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1., 0.]}]})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(http, "get_http_client", lambda: client)
        monkeypatch.setattr(http, "time", SimpleNamespace(perf_counter=time.perf_counter, sleep=lambda _: None))
        with http.collect_http_attempts() as attempts:
            assert OpenAIEmbedder("test", api_key=KEY_A, base_url="https://api.openai.com/v1").embed_query("질문").shape == (2,)
    assert keys == ["Bearer " + KEY_A] * 2
    assert [attempt["status_code"] for attempt in attempts] == [429, 200]
    assert KEY_A not in json.dumps(attempts)


@pytest.mark.parametrize("operation", ["embedding", "generation"])
def test_rejected_personal_key_never_reaches_public_errors_or_trace(personal_clients, lab_env, test_cfg,
                                                                   monkeypatch, caplog, operation):
    from app.core import http
    from app.workers import queue, worker
    a, _ = personal_clients
    body = openai_body(lab_env, test_cfg)
    write_dataset(lab_env, [{"question_id": "q1", "question": "용지 걸림", "gold_pdf_pages": [2]},
                            {"question_id": "q2", "question": "무선 설정", "gold_pdf_pages": [3]}], "personal_dev")
    if operation == "generation":
        from app.config import PipelineConfig
        cfg = PipelineConfig.from_yaml_str(body["config_yaml"]).model_dump()
        cfg["indexes"][0]["embedder"] = {"op": "hash", "params": {"dim": 64}}
        body["config_yaml"] = PipelineConfig.model_validate(cfg).to_yaml()
    calls = []
    def deny(request):
        calls.append(request)
        # Real provider rejection messages can include part of the key. Never persist their body.
        return httpx.Response(401, json={"error": {"message": "Incorrect API key provided: " + KEY_A}})
    with httpx.Client(transport=httpx.MockTransport(deny)) as provider:
        monkeypatch.setattr(http, "get_http_client", lambda: provider)
        response = a.post("/api/replays/run", json=body, headers=SAVED)
        assert response.status_code == 202
        job_id = response.json()["job_id"]
        assert worker.run_next()
    assert len(calls) == 1 and calls[0].headers["Authorization"] == "Bearer " + KEY_A
    assert calls[0].url.path.endswith("embeddings" if operation == "embedding" else "chat/completions")
    job = a.get("/api/replays/runs/" + job_id)
    assert job.json()["status"] == "failed" and "개인 OpenAI API 키" in job.json()["error"]
    assert KEY_A not in job.text and KEY_A not in caplog.text
    assert KEY_A not in a.get("/api/jobs").text and queue.credential(job_id) is None
    for path in (lab_env / "artifacts").rglob("*"):
        if path.is_file():
            assert KEY_A.encode() not in path.read_bytes(), path


def test_generation_model_access_errors_preserve_per_question_results(personal_clients, fake_provider, lab_env,
                                                                     test_cfg, monkeypatch):
    from app.config import PipelineConfig
    from app.core import http
    from app.records import execution
    from app.workers import queue, worker
    a, _ = personal_clients
    body = openai_body(lab_env, test_cfg)
    write_dataset(lab_env, [{"question_id": "q1", "question": "용지 걸림", "gold_pdf_pages": [2]},
                            {"question_id": "q2", "question": "무선 설정", "gold_pdf_pages": [3]}], "personal_dev")
    cfg = PipelineConfig.from_yaml_str(body["config_yaml"]).model_dump()
    cfg["indexes"][0]["embedder"] = {"op": "hash", "params": {"dim": 64}}
    body["config_yaml"] = PipelineConfig.model_validate(cfg).to_yaml()
    calls = []
    def deny(request):
        calls.append(request)
        return httpx.Response(403, json={"error": {"message": "No model access for " + KEY_A}})
    with httpx.Client(transport=httpx.MockTransport(deny)) as provider:
        monkeypatch.setattr(http, "get_http_client", lambda: provider)
        job_id = a.post("/api/replays/run", json=body, headers=SAVED).json()["job_id"]
        assert worker.run_next()
    job = queue.get(job_id)
    assert job["status"] == "done", job["error"]
    assert len(calls) == 2
    rows = [json.loads(line) for line in execution.result_file(job_id, "a@example.test", "results.jsonl").read_text().splitlines()]
    assert len(rows) == 2 and all("403" in row["error"] for row in rows)
    assert KEY_A not in json.dumps(rows)


def test_existing_legacy_experiment_queue_keeps_operator_server_key_policy(lab_env, test_cfg, set_env, monkeypatch):
    """The retired queue kind has no new web entry point; accepted legacy jobs keep their contract."""
    from app.config import PipelineConfig
    from app.core import http
    from app.experiments.runner import create_experiment
    from app.workers import queue, worker
    server_key = "sk-fake-explicit-legacy-server"
    set_env(OPENAI_API_KEY=server_key, OPENAI_BASE_URL="https://operator-managed.example/v1")
    write_dataset(lab_env, [{"question_id": "q1", "question": "용지 걸림", "gold_pdf_pages": [2]}], "legacy_dev")
    cfg = test_cfg.model_dump()
    cfg["generation"] = {"op": "openai", "params": {"model": "test-model"}}
    exp_id = create_experiment("기존 운영자 작업", "operator", PipelineConfig.model_validate(cfg), "legacy_dev")
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={"model": "test-model", "choices": [{"finish_reason": "stop",
            "message": {"content": "후면 커버를 엽니다. [C1]"}}], "usage": {"prompt_tokens": 9, "completion_tokens": 4}})
    with httpx.Client(transport=httpx.MockTransport(respond)) as provider:
        monkeypatch.setattr(http, "get_http_client", lambda: provider)
        job = queue.enqueue(queue.RUN_EXPERIMENT, {"experiment_id": exp_id}, "operator")
        assert worker.run_next()
    assert queue.get(job["job_id"])["status"] == "done", queue.get(job["job_id"])["error"]
    assert len(calls) == 1 and calls[0].url == "https://operator-managed.example/v1/chat/completions"
    assert calls[0].headers["Authorization"] == "Bearer " + server_key
    assert os.environ["OPENAI_API_KEY"] == server_key
