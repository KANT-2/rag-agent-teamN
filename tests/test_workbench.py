from fastapi.testclient import TestClient


def test_hands_on_work_uses_saved_outputs_and_freezes_comparison_baseline(lab_env):
    from app.api.main import app
    from app.api.workbench import current_owner

    client = TestClient(app)
    root = "/api/rag-work"
    spec = client.get(f"{root}/catalog").json()
    settings = {item["key"]: item["config"] for item in spec["workflow"]}
    settings["bm25"]["step"]["params"]["tokenizer"] = "whitespace"
    created = client.post(root, json={"source_file": "sample_manual.pdf", "question": "무선 LAN 설정"})
    assert created.is_success, created.text
    work = created.json()
    path = f"{root}/{work['work_id']}"
    assert work["ready"] == ["parse"]
    assert client.post(f"{path}/steps/chunking", json={"revision": 0, "config": settings["chunking"]}).status_code == 409

    def execute(work, stage, config=None):
        url = f"{root}/{work['work_id']}/steps/{stage}"
        res = client.post(url, json={"revision": work["revision"], "config": settings[stage] if config is None else config})
        assert res.is_success, res.text
        return res.json()

    for stage in settings:
        work = execute(work, stage)["work"]
    assert work["next_stage"] is None
    for stage in ("dense", "bm25", "fusion", "rerank", "context", "prompt"):
        data = client.get(f"{path}/steps/{stage}").json()["result"]
        assert data["total"] > 0, data
    validation = client.get(f"{path}/steps/validation").json()["result"]
    assert validation["summary"]["answer"]

    clone = client.post(f"{path}/comparison", json={"revision": work["revision"]})
    assert clone.is_success, clone.text
    other = clone.json()
    other_path = f"{root}/{other['work_id']}"
    assert other["question"] == work["question"] and other["source_file"] == work["source_file"]
    assert client.get(f"{other_path}/steps/query_embedding").json()["matches_baseline"]

    config = {"prefix": "SSID 토너 ", "use_model_prefix": False, "suffix": ""}
    saved = client.post("/api/stage-settings", json={"stage": "query_embedding", "name": "접두어", "config": config})
    assert saved.is_success, saved.text
    execution = execute(other, "query_embedding", saved.json()["config"])
    assert set(execution["invalidated"]) == {"dense", "fusion", "rerank", "context", "prompt", "generation", "validation"}
    other = execution["work"]
    assert "bm25" in other["completed"]
    vectors = client.get(f"{other_path}/steps/query_embedding?limit=50").json()
    left = client.get(f"{path}/steps/query_embedding?limit=50").json()["result"]
    assert vectors["baseline"]["attempt_id"] == left["attempt_id"]
    assert vectors["baseline"]["rows"] != vectors["result"]["rows"]
    assert client.post(f"{other_path}/steps/query_embedding", json={"revision": 0, "config": config}).status_code == 409

    for stage in execution["invalidated"]:
        other = execute(other, stage)["work"]
    result = client.get(f"{other_path}/steps/validation").json()
    assert result["baseline"]["summary"]["answer"] == validation["summary"]["answer"]
    assert result["result"]["summary"]["answer"]
    assert client.get(f"{path}/steps/validation").json()["result"]["attempt_id"] == validation["attempt_id"]

    app.dependency_overrides[current_owner] = lambda: "another-member"
    try:
        assert client.get(root).json() == []
        assert client.get(path).status_code == 404
        assert client.get(f"{other_path}/steps/validation").status_code == 404
    finally:
        app.dependency_overrides.pop(current_owner)


def test_stage_job_persists_completion_and_failure(lab_env):
    from app.api.main import app

    client = TestClient(app)
    path = "/api/rag-work"
    steps = {item["key"]: item["config"] for item in client.get(f"{path}/catalog").json()["workflow"]}
    work = client.post(path, json={"source_file": "sample_manual.pdf", "question": "사용 방법"}).json()
    path = f"{path}/{work['work_id']}"
    queued = client.post(f"{path}/steps/parse/start", json={"revision": 0, "config": steps["parse"]})
    assert queued.status_code == 202
    work = client.get(path).json()
    assert work["job"]["job_id"] == queued.json()["job_id"]
    assert work["job"]["status"] == "done" and work["job"]["progress"]["completed"] == 1
    assert work["completed"] == ["parse"] and work["revision"] == 1
    failed = client.post(f"{path}/steps/chunking/start", json={"revision": 1, "config": {"levels": []}})
    assert failed.status_code == 202
    work = client.get(path).json()
    assert work["job"]["status"] == "failed" and work["job"]["error"]
    assert work["completed"] == ["parse"] and work["revision"] == 1
