"""Runner contract and actual-provider accounting, with no external API calls."""

from sqlalchemy import select
from app.storage.models import Run
import threading

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import cancellation
from app.accounts import AccountPolicy
from app.api.auth import GoogleAuth, configure_google
from app.api.routes import submission_runner
from app.config import OPENAI_API_BASE_URL, PipelineConfig, Step
from app.core.http import post_with_retry
from app.observability.provider_usage import (
    UnexpectedProviderModel,
    UsageUnavailable,
    collect_usage,
    record_generation,
)
from app.pipeline.offline import build_index
from app.storage import db
from app.submission import grading_key, runner, selection

GEN_MODEL = "gpt-6-luna"
EMBED_MODEL = "text-embedding-3-small"
COMMIT = "c" * 40


@pytest.fixture
def client(lab_env, monkeypatch):
    monkeypatch.delenv("RAG_RUNNER_BEARER_TOKEN", raising=False)
    app = FastAPI()
    origin = "https://lab.example.test"
    configure_google(app, GoogleAuth("client-id", "client-secret", "s" * 48, origin + "/api/auth/google/callback",
                                    origin, AccountPolicy(True, frozenset({"admin@example.test"}), frozenset())))
    app.state.submission_commit_sha = COMMIT
    app.include_router(submission_runner.router)
    with TestClient(app, base_url=origin) as browser:
        yield browser


def _config(base):
    config = base.model_dump()
    config["generation"] = Step(op="openai", params={"model": GEN_MODEL}).model_dump()
    config["indexes"][0]["embedder"] = Step(op="openai", params={"model": EMBED_MODEL}).model_dump()
    return PipelineConfig.model_validate(config)


def test_health_auth_and_strict_input(client, monkeypatch):
    monkeypatch.setattr(selection, "active_submission", lambda: pytest.fail("health cannot access the selection"))
    monkeypatch.setattr(grading_key, "grading_openai_key", lambda: pytest.fail("health cannot read a key"))
    monkeypatch.setenv("RAG_RUNNER_BEARER_TOKEN", "dedicated-runner-test")
    assert client.get("/health").json() == {"status": "ok"}
    assert client.post("/agent/invoke", json={"question": "q"}).status_code == 401
    assert client.post("/agent/invoke", headers={"Authorization": "Bearer rlab_other"}, json={"question": "q"}).status_code == 401
    monkeypatch.delenv("RAG_RUNNER_BEARER_TOKEN")
    for body in (b"\xff", b'{"question":"\\ud800"}', b'{"question":"  "}', b'{"question":4}', b'[]', b'NaN'):
        response = client.post("/agent/invoke", content=body)
        assert response.status_code == 400
    response = client.post("/agent/invoke", content=b" " * (runner.MAX_JSON_BYTES + 1))
    assert response.status_code == 413


def test_runner_requires_active_selection_and_dedicated_key(client, monkeypatch):
    monkeypatch.setattr(runner, "run_query", lambda *_a, **_k: pytest.fail("No execution without selection and key"))
    monkeypatch.setattr(selection, "active_submission", lambda: None)
    assert client.post("/agent/invoke", json={"question": "q"}).status_code == 503
    monkeypatch.setattr(selection, "active_submission", lambda: {"index_version": "pinned", "commit_sha": COMMIT})
    monkeypatch.setattr(grading_key, "grading_openai_key", lambda: None)
    assert client.post("/agent/invoke", json={"question": "q"}, headers={"X-OpenAI-Api-Key": "personal"}).status_code == 503


def test_runner_does_not_execute_snapshot_for_a_different_commit(client, monkeypatch):
    client.app.state.submission_commit_sha = "a" * 40
    monkeypatch.setattr(selection, "active_submission", lambda: {"commit_sha": "b" * 40})
    monkeypatch.setattr(grading_key, "grading_openai_key", lambda: pytest.fail("wrong commit cannot use a key"))
    response = client.post("/agent/invoke", json={"question": "q"})
    assert response.status_code == 503 and "커밋" in response.json()["detail"]
    client.app.state.submission_commit_sha = None
    assert client.post("/agent/invoke", json={"question": "q"}).status_code == 503


def test_runner_pinned_index_models_accounting_and_cache(client, lab_env, test_cfg, monkeypatch):
    fixture_pdf = lab_env / "data" / "pdfs" / "sample_manual.pdf"
    fixture_pdf.rename(fixture_pdf.with_name("inkjet_dcpt830dw.pdf"))
    config = _config(test_cfg)
    calls = []
    models = {"embedding": EMBED_MODEL, "generation": f"{GEN_MODEL}-2026-11-23"}

    def fake_post(url, json, headers, timeout):
        calls.append((url, headers["Authorization"], timeout))
        if url.endswith("/embeddings"):
            assert json["model"] == EMBED_MODEL
            vector = [1.0] + [0.0] * 1535
            data = {"model": models["embedding"],
                    "data": [{"index": i, "embedding": vector} for i in range(len(json["input"]))],
                    "usage": {"total_tokens": 22}}
        else:
            assert json["model"] == GEN_MODEL
            assert "토너 교체" in json["messages"][-1]["content"]
            data = {"model": models["generation"], "choices": [{"message": {"content": "매뉴얼의 순서를 따릅니다 [C1]."}}],
                    "usage": {"prompt_tokens": 121, "completion_tokens": 37, "total_tokens": 158}}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.core.http._post", fake_post)
    iv = build_index(config, openai_api_key="cache-seed-index").index_version
    client.app.state.submission_commit_sha = "a" * 40
    active = {"config": config.model_dump(), "submission_id": "sub_test", "index_version": iv, "commit_sha": "a" * 40}
    monkeypatch.setattr(selection, "active_submission", lambda: active)
    monkeypatch.setattr(grading_key, "grading_openai_key", lambda: "grading-key-only")
    calls.clear()

    request = {"question": " 토너 교체 ", "request_id": "q-test", "future_extension": True}
    response = client.post("/agent/invoke", json=request, headers={"X-OpenAI-Api-Key": "ignored-browser-key"})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["abstained"] is False and "[C1]" not in result["answer"]
    assert set(result) == {"answer", "abstained", "evidence", "retrieved_chunk_ids", "usage"}
    assert result["evidence"][0]["document_id"] == "MAN-INKJET-CVT830"
    assert type(result["evidence"][0]["pdf_page"]) is int
    assert result["retrieved_chunk_ids"][0].startswith("inkjet_dcpt830dw-")
    assert result["usage"] == {"model": GEN_MODEL, "embedding_model": EMBED_MODEL, "input_tokens": 121,
                               "output_tokens": 37, "total_tokens": 158, "cache_hit": False}
    assert [call[0] for call in calls] == [f"{OPENAI_API_BASE_URL}/embeddings", f"{OPENAI_API_BASE_URL}/chat/completions"]
    assert all(authorization == "Bearer grading-key-only" and 0 < timeout <= runner.RUNNER_TIMEOUT_SECONDS
               for _, authorization, timeout in calls)
    row = db.row(select(Run.created_by, Run.index_version, Run.question))
    assert tuple(row.values()) == ("submission:sub_test", iv, "토너 교체")

    calls.clear()
    repeated = client.post("/agent/invoke", json=request).json()
    assert calls == []
    assert repeated["usage"] == {"model": GEN_MODEL, "embedding_model": EMBED_MODEL, "input_tokens": 0,
                                 "output_tokens": 0, "total_tokens": 0, "cache_hit": True}

    config.cache.retrieval = config.cache.query_embedding = "bypass"
    active["config"] = config.model_dump()
    partly_cached = client.post("/agent/invoke", json=request).json()
    assert [call[0] for call in calls] == [f"{OPENAI_API_BASE_URL}/embeddings"]
    assert partly_cached["usage"]["total_tokens"] == 0 and partly_cached["usage"]["cache_hit"] is False

    config.cache.enabled = False
    active["config"] = config.model_dump()
    for service, wrong_model, endpoint in (("embedding", "text-embedding-3-large", "/embeddings"),
                                          ("generation", f"{GEN_MODEL}-mini-2026-11-23", "/chat/completions")):
        previous = models[service]
        models[service] = wrong_model
        calls.clear()
        invalid = client.post("/agent/invoke", json=request)
        assert invalid.status_code == 502 and "usage" not in invalid.json()
        assert calls[-1][0] == OPENAI_API_BASE_URL + endpoint
        models[service] = previous


def test_v2_evidence_rank_and_size_limits():
    from app.observability.provider_usage import ProviderUsage

    contexts = [{"chunk_id": str(i), "source_file": "laser_dcpl2508dw.pdf", "pdf_pages": [i + 1],
                 "section_title": "부록"} for i in range(9)]
    citations = [{"chunk_id": str(i), "source_file": "laser_dcpl2508dw.pdf", "pdf_page": i + 1,
                  "exists_in_context": True} for i in range(9)]
    citations.insert(0, {**citations[0], "pdf_page": True})
    citations.insert(1, {**citations[0], "pdf_page": 600})
    citations.insert(2, {**citations[0], "source_file": "wrong_filename.pdf"})
    result = {"generation": {"answer": "가" * 4000 + " [C1]"}, "context": contexts,
              "validation": {"status": "valid", "citations": citations},
              "retrieval": [{"chunk_id": str(i) + "나" * 2500} for i in range(25)]}
    usage = ProviderUsage(generation_calls=1, input_tokens=100, output_tokens=30)
    payload = runner._response(result, usage, GEN_MODEL, EMBED_MODEL)
    assert len(payload["retrieved_chunk_ids"]) == 20
    assert [row["pdf_page"] for row in payload["evidence"]] == [1, 2, 3, 4, 5]
    assert all(row["document_id"] == "MAN-LASER-CVL2508" for row in payload["evidence"])
    encoded = submission_runner._json_response(payload)
    assert len(encoded.body) <= runner.MAX_JSON_BYTES
    assert encoded.body.decode("utf-8")
    assert payload["retrieved_chunk_ids"] == [r["chunk_id"] for r in result["retrieval"][:len(payload["retrieved_chunk_ids"])]]
    result["validation"] = {"status": "invalid_citation", "citations": citations}
    unguided = runner._response(result, usage, GEN_MODEL, EMBED_MODEL)
    assert unguided["abstained"] and unguided["evidence"] == [] and unguided["answer"]


def test_collects_each_generation_call_and_rejects_invented_usage():
    first = {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}
    with collect_usage(GEN_MODEL, EMBED_MODEL) as usage:
        record_generation(GEN_MODEL, GEN_MODEL, first)
        record_generation(GEN_MODEL, f"{GEN_MODEL}-2026-11-23", {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6})
        with pytest.raises(UsageUnavailable):
            record_generation(GEN_MODEL, GEN_MODEL, {"prompt_tokens": 0, "completion_tokens": 0})
        for unverified in (None, f"{GEN_MODEL}-2026-02-30", f"{GEN_MODEL}-mini-2026-11-23"):
            with pytest.raises(UnexpectedProviderModel):
                record_generation(GEN_MODEL, unverified, first)
    assert (usage.generation_calls, usage.input_tokens, usage.output_tokens) == (2, 8, 5)


def test_runner_times_out_without_masking_errors(client, test_cfg, monkeypatch):
    active = {"config": _config(test_cfg).model_dump(), "submission_id": "sub_test", "index_version": "pinned",
              "commit_sha": COMMIT}
    monkeypatch.setattr(selection, "active_submission", lambda: active)
    monkeypatch.setattr(grading_key, "grading_openai_key", lambda: "grading")

    def upstream_timeout(*_args, **_kwargs):
        raise httpx.ReadTimeout("provider did not finish")

    monkeypatch.setattr(runner, "run_query", upstream_timeout)
    assert client.post("/agent/invoke", json={"question": "q"}).status_code == 504
    complete = threading.Event()
    release = threading.Event()

    def blocked(*_args, **_kwargs):
        try:
            release.wait(timeout=1)
            cancellation.checkpoint()
        finally:
            complete.set()

    monkeypatch.setattr(runner, "RUNNER_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(runner, "run_query", blocked)
    try:
        assert client.post("/agent/invoke", json={"question": "q"}).status_code == 504
        assert not complete.is_set()
    finally:
        release.set()
    assert complete.wait(timeout=1)


def test_retry_has_one_deadline(monkeypatch):
    now = [15.0]
    timeouts = []

    def fake_post(*_args, timeout, **_kwargs):
        timeouts.append(timeout)
        now[0] += 0.1
        return httpx.Response(429)

    def delay(seconds):
        now[0] += seconds

    monkeypatch.setattr(cancellation.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(cancellation.time, "sleep", delay)
    monkeypatch.setattr("app.core.http._post", fake_post)
    with cancellation.deadline_scope(15.4), pytest.raises(cancellation.DeadlineExceeded):
        post_with_retry("https://not-used.test", json={}, headers={}, timeout=60)
    assert timeouts == [pytest.approx(0.4)]
