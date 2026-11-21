import base64

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api import web
from app.config import ChunkConfig, EmbedConfig
from app.pipeline.offline import build_index


def test_server_file_editor_is_removed():
    from app.api.main import app

    client = TestClient(app)
    home = client.get("/")
    assert home.status_code == 200
    assert 'id="app-root"' in home.text and '/assets/react-app.js' in home.text
    assert 'data-view="workspace"' not in home.text
    assert client.get("/api/workspace/files").status_code == 404
    assert client.get("/api/workspace/file", params={"path": "configs/baseline.yaml"}).status_code == 404
    assert client.put("/api/workspace/file", params={"path": "configs/baseline.yaml"},
                      json={"text": "name: sample", "revision": ""}).status_code == 404
    assert client.get("/api/config/default").status_code == 200


def test_build_job_status_then_query_with_context_without_generation(lab_env, test_cfg):
    from app.api.main import app
    from app.workers.worker import main as work

    client = TestClient(app)
    config = test_cfg.model_dump()
    build = client.post("/api/indexes", json={"config": config})
    assert build.status_code == 200
    job_url = f"/api/jobs/{build.json()['job_id']}"
    assert client.get(job_url).json()["status"] == "queued"
    assert client.get("/api/jobs/missing").status_code == 404
    work(once=True)
    finished = client.get(job_url).json()
    assert finished["status"] == "done"
    index = finished["result"]["index_version"]

    query = {"question": "무선 LAN 설정", "index_version": index, "config": config, "generate": False}
    plain = client.post("/api/query", json=query).json()
    result = client.post("/api/query", json={**query, "include_context": True}).json()
    assert plain["retrieval"] == result["retrieval"]
    assert "context" not in plain and result["context"]
    assert "generation" not in result and "context_assembly" in result["stage_timings_ms"]


def test_saved_stages_create_an_answer_comparison_for_direct_questions(lab_env, test_cfg, monkeypatch):
    from app.api.main import app
    from app.core.generation.providers import MockProvider
    from app.experiments import setup
    from app.operators import answer_ops
    from app.storage import db
    from app.workers.worker import main as work

    monkeypatch.setattr(setup, "baseline", lambda: test_cfg)
    client = TestClient(app)

    def save(stage, name, config):
        response = client.post("/api/stage-settings", json={"stage": stage, "name": name, "config": config})
        assert response.status_code == 200, response.text
        return response.json()["setting_id"]

    raw = test_cfg.model_dump()
    answer = {field: raw[field] for field in setup.ANSWER_FIELDS}
    a = {"parse": save("parse", "기준 파서", raw["parse"]),
         "embed": save("embed", "공통 해시", raw["indexes"][0]["embedder"]),
         "retrieval": save("retrieval", "벡터 검색", {"method": "dense", "top_k": 2}),
         "chunking": save("chunking", "기준 청킹", raw["chunking"]),
         "answer": save("answer", "공통 답변", answer)}
    raw["chunking"]["levels"][0]["steps"][-1]["params"].update(size=110, overlap=10)
    b = {"chunking": save("chunking", "짧은 청킹", raw["chunking"])}
    assert len(client.get("/api/stage-settings").json()["settings"]) == 6
    response = client.post("/api/experiments/comparison", json={"a": a, "b": b, "questions": ["TS-05 오류가 나면?", "토너 교체 방법은?"]})
    assert response.status_code == 200, response.text
    pair = response.json()
    assert len(pair["job_ids"]) == 2
    work(once=True)
    left, right = [client.get(f"/api/experiments/{exp_id}").json() for exp_id in pair["experiments"]]
    for result in (left, right):
        assert result["experiment"]["status"] == "done"
        assert [row["question_id"] for row in result["results"]] == ["q1", "q2"]
        assert all(row["answer"] and row["retrieved"] for row in result["results"])
    assert left["experiment"]["dataset_version"] == right["experiment"]["dataset_version"]
    assert left["experiment"]["notes"]["comparison"]["peer"] == right["experiment"]["experiment_id"]
    configs = [client.get(f"/api/experiments/{exp_id}/config").json() for exp_id in pair["experiments"]]
    assert configs[0]["parse"] == configs[1]["parse"]
    assert configs[0]["retrieval"] == configs[1]["retrieval"]
    assert configs[0]["chunking"] != configs[1]["chunking"]
    assert all(configs[0][field] == configs[1][field] == answer[field] for field in setup.ANSWER_FIELDS)

    token = "isolated-comparison-test-token"
    keys = []

    def provider(name, *, openai_api_key=None):
        assert name == "openai"
        keys.append(openai_api_key)
        return MockProvider()

    monkeypatch.setattr(answer_ops, "get_provider", provider)
    openai_setting = save("answer", "OpenAI 답변", {**answer, "generation": {
        "op": "openai", "params": {"model": "isolated-test-model"}}})
    response = client.post("/api/experiments/comparison", headers={"X-OpenAI-Api-Key": token},
                           json={"a": {**a, "answer": openai_setting}, "b": b, "questions": ["SSID를 어디서 확인하나요?"]})
    assert response.status_code == 200, response.text
    assert response.json()["browser_key"] and not response.json()["job_ids"]
    assert keys and all(key == token for key in keys)
    for exp_id in response.json()["experiments"]:
        item = client.get(f"/api/experiments/{exp_id}").json()
        assert item["experiment"]["status"] == "done" and item["results"][0]["answer"]
    assert not any(token in statement for statement in db.get_conn().iterdump())


def test_web_reads_artifacts_and_lab_data(lab_env, test_cfg):
    index = build_index(test_cfg)
    assert web.overview()["documents"] == 1
    # manifest, chunks, vectors, vector_manifest, repr(인덱스별 색인 텍스트), docs(문서 원문)
    assert len(web.artifacts("indexes", limit=50, offset=0)) == 6
    vectors = f"indexes/{index.index_version}/vectors.npy"
    artifact = web.artifact_item(vectors, row=1)
    assert artifact["shape"] == [index.chunk_count, index.embedding_dim]
    assert len(artifact["data"]) == index.embedding_dim
    assert web.artifact_download(vectors).body.startswith(b"\x93NUMPY")
    with pytest.raises(HTTPException) as out_of_range:
        web.artifact_item(vectors, row=index.chunk_count + 1)
    assert out_of_range.value.status_code == 416

    filename = web.documents()[0]
    doc = web.document_page(filename, 2)
    assert doc["page"].pdf_page == 2
    assert base64.b64decode(doc["image"].split(",", 1)[1]).startswith(b"\x89PNG")
    chunks = web.preview_chunks(web.ChunkPreview(filename=filename, chunk=ChunkConfig(), page=2))
    assert chunks["chunks"]
    embedding = web.preview_embeddings(web.EmbeddingPreview(texts=["토너", "드럼"], embed=EmbedConfig(provider="hash")),
                                       None)
    assert len(embedding["similarity"]) == 2
    ranked = web.preview_embeddings(web.EmbeddingPreview(texts=["토너 교체", "무선 연결"], query="토너 교체",
                                                           embed=EmbedConfig(provider="hash")), None)
    assert ranked["query_similarity"][0] > ranked["query_similarity"][1]


def test_run_and_trace_lists_filter_by_source_search_and_page(lab_env, test_cfg):
    from fastapi import Response

    from app.api import main
    from app.pipeline.online import run_query
    from app.storage import db

    iv = build_index(test_cfg).index_version
    manual = run_query("MFC-B200DW 용지 걸림", test_cfg, iv, generate=False)
    batch = run_query("토너 교체 방법", test_cfg, iv, generate=False)
    db.get_conn().execute("UPDATE runs SET experiment_id='exp_x' WHERE run_id=?", (batch["run_id"],))

    response = Response()
    assert [r["run_id"] for r in main.runs(response, source="manual")] == [manual["run_id"]]
    assert response.headers["X-Total-Count"] == "1"
    assert [r["run_id"] for r in main.runs(Response(), source="experiment")] == [batch["run_id"]]
    assert [r["run_id"] for r in main.runs(Response(), search="토너")] == [batch["run_id"]]
    page = Response()
    assert len(main.runs(page, limit=1, offset=1)) == 1 and page.headers["X-Total-Count"] == "2"

    listed = web.traces(Response(), source="manual")
    assert [t["trace_id"] for t in listed] == [manual["trace_id"]]
    assert listed[0]["question"] == "MFC-B200DW 용지 걸림" and listed[0]["total_ms"] > 0 and listed[0]["has_error"] == 0
    assert [t["trace_id"] for t in web.traces(Response(), source="experiment")] == [batch["trace_id"]]
    assert [t["stage_type"] for t in web.traces(Response(), source="index")] == ["offline"]
    assert web.traces(Response(), errors_only=True) == []
    total = Response()
    web.traces(total, limit=1)
    assert total.headers["X-Total-Count"] == "3"
    assert "job_counts" in web.overview()


def test_root_routes_require_same_google_session_as_api(monkeypatch):
    from app.api.auth import CALLBACK_PATH, GoogleAuth
    from app.api.main import app

    origin = "https://lab.example.test"
    settings = GoogleAuth("test-client", "test-secret", "s" * 48, origin + CALLBACK_PATH,
                          origin, frozenset({"member@example.test"}), frozenset())
    monkeypatch.setattr(app.state, "google_auth", settings, raising=False)
    client = TestClient(app)
    assert client.get("/runs").status_code == 401
    assert client.get("/api/runs").status_code == 401


def test_experiment_config(lab_env, test_cfg):
    from app.api import main
    from app.experiments.runner import create_experiment

    import json

    case = {"question_id": "q1", "question": "토너 교체", "gold_source_file": "sample_manual.pdf",
            "gold_pdf_pages": [5], "origin": "smoke"}
    (lab_env / "data" / "eval" / "smoke.jsonl").write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    exp_id = create_experiment("cfg", "t", test_cfg, "smoke")
    assert main.experiment_config(exp_id)["chunking"]["levels"][0]["steps"][-1]["params"]["size"] == 200
    with pytest.raises(HTTPException):
        main.experiment_config("exp_missing")


def test_llm_models_use_the_execution_key_and_list_endpoint(lab_env, monkeypatch):
    import httpx
    from app.api.main import app
    from app.config import get_settings
    from app.core.generation.providers import MODEL_LIST_TTL
    from app.storage import db

    monkeypatch.setenv("OPENAI_BASE_URL", "https://compat.example.test/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "server-key-for-test")
    monkeypatch.setenv("OPENAI_MODEL", "configured-default")
    get_settings.cache_clear()
    calls = []
    available_model = "gpt-account-test"

    def models(url, *, headers, timeout):
        calls.append((url, headers["Authorization"]))
        response = {"data": [{"id": name} for name in (available_model, "text-embedding-account-test",
                    "gpt-image-test", available_model)]}
        if headers["Authorization"] == "Bearer denied-key-for-test":
            return httpx.Response(403, request=httpx.Request("GET", url))
        return httpx.Response(200, json=response, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", models)
    client = TestClient(app)
    url = "/api/llm/models"
    browser_key = {"X-OpenAI-Api-Key": "browser-key-for-test"}
    result = client.get(url, headers=browser_key)
    assert result.headers["Cache-Control"] == "no-store"
    saved = result.json()
    assert saved["default"] == "configured-default" and saved["status"] == "ok"
    assert saved["options"] == ["gpt-account-test"] and saved["embedding_options"] == ["text-embedding-account-test"]
    assert saved["fetched_at"] < saved["expires_at"] and saved["stale"] is False
    assert client.get(url, headers=browser_key).json() == saved
    assert client.get(url).json()["status"] == "ok"
    denied = client.get(url, headers={"X-OpenAI-Api-Key": "denied-key-for-test"})
    assert denied.json()["status"] == "denied" and denied.json()["options"] == []
    assert calls == [("https://api.openai.com/v1/models", "Bearer browser-key-for-test"),
                     ("https://compat.example.test/v1/models", "Bearer server-key-for-test"),
                     ("https://api.openai.com/v1/models", "Bearer denied-key-for-test")]
    monkeypatch.setenv("OPENAI_API_KEY", "")
    get_settings.cache_clear()
    assert client.get(url).json()["status"] == "key_required"
    assert len(calls) == 3

    available_model = "gpt-new-test"
    assert client.post(f"{url}/refresh", headers=browser_key).json()["options"] == ["gpt-new-test"]
    assert client.get(url, headers=browser_key).json()["options"] == ["gpt-new-test"]
    assert len(calls) == 4
    db.get_conn().execute("UPDATE openai_model_catalogs SET fetched_at=fetched_at-?", (MODEL_LIST_TTL + 1,))
    available_model = "gpt-after-expiry"
    assert TestClient(app).get(url, headers=browser_key).json()["options"] == ["gpt-after-expiry"]
    assert len(calls) == 5

    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("test connection failure")

    monkeypatch.setattr(httpx, "get", unavailable)
    stale = client.post(f"{url}/refresh", headers=browser_key).json()
    assert stale["stale"] and stale["options"] == ["gpt-after-expiry"]
