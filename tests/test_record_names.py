from fastapi.testclient import TestClient

from app.api.auth import current_owner
from app.api.main import app
from app.experiments import runner
from app.experiments.workbench import records


def test_rename_work_preserves_stage_results_and_pending_job(lab_env):
    client = TestClient(app)
    root = "/api/rag-work"
    created = client.post(root, json={"name": "원래 작업", "source_file": "sample_manual.pdf"}).json()
    work_id = created["work_id"]
    path = f"{root}/{work_id}"
    config = records.get_record(work_id, "local")["state"]["configs"]
    req = {"revision": created["revision"], "config": config["parse"]}
    completed = client.post(f"{path}/steps/parse", json=req)
    assert completed.is_success, completed.text
    revision = completed.json()["work"]["revision"]
    queued = client.post(f"{path}/steps/chunking/start", json={"revision": revision, "config": config["chunking"]})
    assert queued.is_success, queued.text
    before = records.get_record(work_id, "local")
    old_job = client.get(path).json()["job"]
    rename = {"previous_name": "원래 작업", "name": "  사용자 설명서 작업  "}
    result = client.put(f"{path}/name", json=rename)
    assert result.is_success and result.json()["name"] == "사용자 설명서 작업"
    assert client.put(f"{path}/name", json=rename).is_success
    assert client.put(f"{path}/name", json={**rename, "name": "다른 탭"}).status_code == 409
    assert client.get(path).json()["job"] == old_job
    after = records.get_record(work_id, "local")
    assert {k: after[k] for k in before if k not in ("name", "updated_at")} == {
        k: v for k, v in before.items() if k not in ("name", "updated_at")}
    assert after["state"]["outputs"] and after["revision"] == revision
    assert client.get(root, params={"search": "사용자 설명서"}).json()[0]["work_id"] == work_id
    for invalid in ("  ", "가" * 121):
        assert client.put(f"{path}/name", json={"name": invalid}).status_code == 422
    app.dependency_overrides[current_owner] = lambda: "another-member"
    try:
        assert client.put(f"{path}/name", json={"name": "다른 사용자"}).status_code == 404
    finally:
        app.dependency_overrides.pop(current_owner)


def test_rename_experiment_preserves_config_and_results(lab_env, test_cfg):
    client = TestClient(app)
    experiment_id = runner.create_experiment("기존 실험", "local", test_cfg, "custom", questions=["인쇄 순서는?"])
    path = f"/api/experiments/{experiment_id}"
    before = client.get(path).json()
    rename = {"name": "  검증 실험  ", "previous_name": "기존 실험"}
    assert client.put(f"{path}/name", json=rename).json() == {"experiment_id": experiment_id, "name": "검증 실험"}
    assert client.put(f"{path}/name", json=rename).is_success
    assert client.put(f"{path}/name", json={"name": "과거 편집", "previous_name": "기존 실험"}).status_code == 409
    before["experiment"]["name"] = "검증 실험"
    assert client.get(path).json() == before
    assert next(r for r in client.get("/api/experiments?compact=true").json() if r["experiment_id"] == experiment_id)["name"] == "검증 실험"
    for invalid in ("", "가" * 201):
        assert client.put(f"{path}/name", json={"name": invalid}).status_code == 422
    assert client.put("/api/experiments/missing/name", json={"name": "없는 항목"}).status_code == 404
