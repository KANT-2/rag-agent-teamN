
from sqlalchemy import select, update
from app.storage.models import Base, Experiment
import base64

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.routes import artifacts, documents, experiments, runs
from app.pipeline.offline import build_index

OWNER = "local"


def test_home_serves_the_web_app():
    from app.api.main import app

    client = TestClient(app)
    home = client.get("/")
    assert home.status_code == 200
    assert 'id="app-root"' in home.text and '/assets/react-app.js' in home.text
    assert client.get("/api/config/default").status_code == 200


@pytest.mark.parametrize("path", [
    "/home", "/rag-work?work=example&stage=parse", "/traces?trace=example", "/experiments?exp=example",
    "/submission", "/pdf?doc=sample_manual.pdf&page=2", "/chunking", "/embedding", "/retrieval",
    "/artifacts?path=indexes%2Fexample%2Fvectors.npy&row=2", "/settings",
])
def test_screen_urls_serve_the_app_on_direct_load_and_refresh(path):
    from app.api.main import app

    client = TestClient(app)
    for _ in range(2):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert 'id="app-root"' in response.text and '/assets/react-app.js' in response.text
        assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/unknown-screen", "/api/not-a-route", "/api/runs/not/a/route"])
def test_frontend_routes_do_not_swallow_missing_api_or_unknown_paths(path):
    from app.api.main import app

    response = TestClient(app).get(path)
    assert response.status_code == 404 and "app-root" not in response.text


def test_api_only_host_does_not_serve_the_web_app():
    from app.api.main import create_app

    client = TestClient(create_app(serve_web=False))
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 307 and home.headers["location"] == "/docs"
    assert client.get("/assets/styles.css").status_code == 404
    assert client.get("/pdf").status_code == 404
    assert client.get("/settings").status_code == 404
    assert client.get("/docs").status_code == 200
    assert client.get("/api/config/default").status_code == 200


def test_web_assets_negotiate_gzip(monkeypatch, tmp_path):
    from app.api import main

    web = tmp_path / "web"
    web.mkdir()
    script = b"console.log('RAG Lab');\n" * 512
    (web / "react-app.js").write_bytes(script)
    monkeypatch.setattr(main, "ROOT", tmp_path)
    client = TestClient(main.create_app())
    compressed = client.get("/assets/react-app.js", headers={"Accept-Encoding": "gzip"})
    assert compressed.headers["content-encoding"] == "gzip"
    assert "Accept-Encoding" in compressed.headers["vary"]
    assert compressed.content == script
    plain = client.get("/assets/react-app.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers
    assert plain.content == script


def test_pdf_preview_can_load_text_and_image_independently(lab_env):
    from app.api.main import app

    client = TestClient(app)
    doc_path = "/api/documents/sample_manual.pdf"
    document = client.get(doc_path)
    assert document.status_code == 200
    assert document.json()["page_count"] == 5 and document.json()["toc"]
    assert document.json()["page_ratio"] > 0

    text_only = client.get(f"{doc_path}/pages/2", params={"include_image": False, "include_metadata": False})
    assert text_only.status_code == 200 and set(text_only.json()) == {"page"}
    assert text_only.json()["page"]["pdf_page"] == 2
    with_image = client.get(f"{doc_path}/pages/2", params={"include_metadata": False})
    assert with_image.status_code == 200 and with_image.json()["image"].startswith("data:image/png;base64,")

    image_path = f"{doc_path}/pages/2/image"
    image = client.get(image_path)
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    cached = client.get(image_path, headers={"If-None-Match": image.headers["etag"]})
    assert cached.status_code == 304 and cached.content == b""


def test_build_job_status_then_query_with_context_without_generation(lab_env, test_cfg):
    from app.api.main import app
    from app.pipeline.online import run_query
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

    assert client.post("/api/query", json={"question": "무선 LAN 설정", "index_version": index}).status_code == 404
    plain = run_query("무선 LAN 설정", test_cfg, index, "local", generate=False)
    result = run_query("무선 LAN 설정", test_cfg, index, "local", generate=False, include_context=True)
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

    monkeypatch.setattr(setup, "baseline_config", lambda: test_cfg)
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

    # 실험 행을 읽은 직후 다시 실행이 시작되어 새 시도(active_attempt)가 커밋돼도, 응답은 한 시점의 상태여야 한다
    import threading

    from app.experiments import runner
    read_results = runner.experiment_results

    def rerun_then_read(exp_id, run_id=None):
        rerun = threading.Thread(target=db.execute, args=(update(Experiment).where(Experiment.experiment_id == exp_id)
                                                          .values(status="running", active_attempt="rerun-attempt"),))
        rerun.start()
        rerun.join(timeout=30)
        assert not rerun.is_alive()
        return read_results(exp_id, run_id)

    monkeypatch.setattr(runner, "experiment_results", rerun_then_read)
    seen = client.get(f"/api/experiments/{left['experiment']['experiment_id']}").json()
    monkeypatch.setattr(runner, "experiment_results", read_results)
    assert seen["experiment"]["status"] == "done" and len(seen["results"]) == 2, seen["experiment"]["status"]
    assert client.get(f"/api/experiments/{left['experiment']['experiment_id']}").json()["experiment"]["status"] == "running"
    assert left["experiment"]["notes"]["comparison"]["peer"] == right["experiment"]["experiment_id"]
    configs = [client.get(f"/api/experiments/{exp_id}/config").json() for exp_id in pair["experiments"]]
    assert configs[0]["parse"] == configs[1]["parse"]
    assert configs[0]["retrieval"] == configs[1]["retrieval"]
    assert configs[0]["chunking"] != configs[1]["chunking"]
    assert all(configs[0][field] == configs[1][field] == answer[field] for field in setup.ANSWER_FIELDS)

    token = "isolated-comparison-test-token"
    keys = []

    def provider(name, *, api_key=None, base_url=""):
        assert name == "openai"
        keys.append(api_key)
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
    assert all(token not in str(record) for model in Base.__subclasses__() for record in db.rows(select(model)))


def test_web_reads_artifacts_and_lab_data(lab_env, test_cfg):
    index = build_index(test_cfg)
    assert experiments.overview()["documents"] == 1
    # manifest, chunks, vectors, vector_manifest, repr(인덱스별 색인 텍스트), docs(문서 원문)
    assert len(artifacts.artifacts("indexes", OWNER, limit=50, offset=0)) == 6
    vectors = f"indexes/{index.index_version}/vectors.npy"
    artifact = artifacts.artifact_item(vectors, OWNER, row=1)
    assert artifact["shape"] == [index.chunk_count, index.embedding_dim]
    assert len(artifact["data"]) == index.embedding_dim
    assert artifacts.artifact_download(vectors, OWNER).body.startswith(b"\x93NUMPY")
    with pytest.raises(HTTPException) as out_of_range:
        artifacts.artifact_item(vectors, OWNER, row=index.chunk_count + 1)
    assert out_of_range.value.status_code == 416

    filename = documents.documents()[0]
    doc = documents.document_page(filename, 2)
    assert doc["page"].pdf_page == 2
    assert base64.b64decode(doc["image"].split(",", 1)[1]).startswith(b"\x89PNG")


def test_run_and_trace_lists_filter_by_source_search_and_page(lab_env, test_cfg):
    from fastapi import Response

    from app.pipeline.online import run_query

    iv = build_index(test_cfg, created_by="index-builder@example.com").index_version
    manual = run_query("MFC-B200DW 용지 걸림", test_cfg, iv, created_by="question-author@example.com", generate=False)
    batch = run_query("토너 교체 방법", test_cfg, iv, generate=False, experiment_id="exp_x")

    response = Response()
    assert [r["run_id"] for r in runs.runs(response, OWNER, source="manual")] == [manual["run_id"]]
    assert response.headers["X-Total-Count"] == "1"
    assert [r["run_id"] for r in runs.runs(Response(), OWNER, source="experiment")] == [batch["run_id"]]
    assert [r["run_id"] for r in runs.runs(Response(), OWNER, search="토너")] == [batch["run_id"]]
    page = Response()
    assert len(runs.runs(page, OWNER, limit=1, offset=1)) == 1 and page.headers["X-Total-Count"] == "2"

    listed = runs.traces(Response(), OWNER, source="manual")
    assert listed[0]["created_by"] == "question-author@example.com"
    assert [t["trace_id"] for t in listed] == [manual["trace_id"]]
    assert listed[0]["question"] == "MFC-B200DW 용지 걸림" and listed[0]["total_ms"] > 0 and listed[0]["has_error"] == 0
    assert [t["trace_id"] for t in runs.traces(Response(), OWNER, source="experiment")] == [batch["trace_id"]]
    assert [t["stage_type"] for t in runs.traces(Response(), OWNER, source="index")] == ["offline"]
    assert runs.traces(Response(), OWNER, source="index")[0]["created_by"] == "index-builder@example.com"
    assert runs.traces(Response(), OWNER, errors_only=True) == []
    total = Response()
    runs.traces(total, OWNER, limit=1)
    assert total.headers["X-Total-Count"] == "3"
    assert "job_counts" in experiments.overview()


def test_api_requires_the_google_session(monkeypatch):
    from app.accounts import AccountPolicy
    from app.api.auth import CALLBACK_PATH, GoogleAuth
    from app.api.main import app

    origin = "https://lab.example.test"
    settings = GoogleAuth("test-client", "test-secret", "s" * 48, origin + CALLBACK_PATH,
                          origin, AccountPolicy(True, frozenset({"member@example.test"}), frozenset()))
    monkeypatch.setattr(app.state, "google_auth", settings, raising=False)
    client = TestClient(app)
    assert client.get("/api/runs").status_code == 401
    assert client.get("/api/session").status_code == 200
    assert client.get("/runs").status_code == 404  # API 는 /api 아래에만 있다


def test_experiment_config(lab_env, test_cfg):
    import json

    from app.experiments.runner import create_experiment

    case = {"question_id": "q1", "question": "토너 교체", "gold_source_file": "sample_manual.pdf",
            "gold_pdf_pages": [5], "origin": "smoke"}
    (lab_env / "data" / "eval" / "smoke.jsonl").write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    exp_id = create_experiment("cfg", "t", test_cfg, "smoke")
    assert experiments.experiment_config(exp_id)["chunking"]["levels"][0]["steps"][-1]["params"]["size"] == 200
    with pytest.raises(HTTPException):
        experiments.experiment_config("exp_missing")


def test_llm_models_use_the_execution_key_and_list_endpoint(lab_env, monkeypatch, set_env):
    import itertools
    import time
    from types import SimpleNamespace

    import httpx

    from app.api.main import app
    from app.storage import model_catalog
    from app.storage.model_catalog import MODEL_LIST_TTL

    set_env(OPENAI_BASE_URL="https://compat.example.test/v1", OPENAI_API_KEY="server-key-for-test",
            OPENAI_MODEL="configured-default")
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
    set_env(OPENAI_API_KEY="")
    assert client.get(url).json()["status"] == "key_required"
    assert len(calls) == 3

    available_model = "gpt-new-test"
    assert client.post(f"{url}/refresh", headers=browser_key).json()["options"] == ["gpt-new-test"]
    assert client.get(url, headers=browser_key).json()["options"] == ["gpt-new-test"]
    assert len(calls) == 4
    later = itertools.count(time.time() + MODEL_LIST_TTL + 1, 0.001)  # 하루가 지난 뒤에도 흐르는 시계
    monkeypatch.setattr(model_catalog, "time", SimpleNamespace(time=lambda: next(later)))
    available_model = "gpt-after-expiry"
    assert TestClient(app).get(url, headers=browser_key).json()["options"] == ["gpt-after-expiry"]
    assert len(calls) == 5

    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("test connection failure")

    monkeypatch.setattr(httpx, "get", unavailable)
    stale = client.post(f"{url}/refresh", headers=browser_key).json()
    assert stale["stale"] and stale["options"] == ["gpt-after-expiry"]
