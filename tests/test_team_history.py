"""팀 결과는 함께 읽고, 쓰기·취소·개인 키·가져오기 이력은 본인만 다룬다."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import NoResultFound

from app.experiments.workbench import records, steps
from app.storage import team_members

A, B = "member-a@example.test", "member-b@example.test"


def test_nickname_search_uses_saved_and_generated_names(lab_env):
    work = records.create(records.WorkRequest(source_file="sample_manual.pdf"), A)
    generated = team_members.profile(A)["display_name"]
    assert records.list_work(B, generated)[0]["work_id"] == work["work_id"]
    team_members.rename(A, "작성자 가")
    assert records.list_work(B, "작성자 가")[0]["created_by"] == A
    assert not records.list_work(B, generated)
    team_members.rename(A, "작성자 가 변경")
    assert records.list_work(B, "작성자 가 변경")[0]["can_edit"] is False
    assert team_members.profile(A)["display_name"] == "작성자 가 변경"


def test_operator_cli_uses_main_nickname_rules(lab_env, monkeypatch, capsys):
    from scripts.team_members import main
    monkeypatch.setattr("sys.argv", ["team_members", A, "  작성자   가  "])
    main()
    assert team_members.profile(A)["display_name"] == "작성자 가"
    assert "작성자 가" in capsys.readouterr().out
    for name in ("가", "가" * 31, A, "작성자 가"):
        monkeypatch.setattr("sys.argv", ["team_members", B, name])
        with pytest.raises(ValueError):
            main()


def test_shared_work_can_be_copied_before_or_after_execution(lab_env, test_cfg, monkeypatch):
    monkeypatch.setattr(records, "baseline_config", lambda: test_cfg)
    original = records.create(records.WorkRequest(source_file="sample_manual.pdf"), A)
    work_id = original["work_id"]
    copied = records.compare(work_id, B, records.ComparisonRequest(revision=0))
    assert copied["can_edit"] and copied["created_by"] == B and copied["comparison"] is None
    current = records.get_record(work_id, A)
    steps.run(work_id, A, "parse", steps.StepRequest(revision=0, config=current["state"]["configs"]["parse"]), None)
    original = records.get_record(work_id, A)
    copied = records.compare(work_id, B, records.ComparisonRequest(revision=original["revision"]))
    assert copied["comparison"]["work_id"] == work_id
    assert records.get_record(copied["work_id"], B)["state"] == original["state"]
    with pytest.raises(NoResultFound):
        records.get_record(work_id, B)
    with pytest.raises(NoResultFound):
        records.apply_stage_config(work_id, B, "parse", records.StageConfigRequest(revision=original["revision"], config={"op": "pymupdf"}))
    records.apply_stage_config(copied["work_id"], B, "parse", records.StageConfigRequest(
        revision=copied["revision"], config={"op": "pymupdf"}))
    assert records.get_record(work_id, A) == original


def test_api_team_results_open_reuse_and_preserve_owner_writes(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.workers.worker import run_next
    from tests.test_workbench_sources import create_work, data_chain, use_result

    client = TestClient(app)
    with as_owner(A):
        parsed, chunks, embedded = data_chain(client, "sample_manual.pdf", test_cfg.chunking.model_dump())
        work = use_result(client, create_work(client), "embed", embedded)
        root = f"/api/rag-work/{work['work_id']}"
        generated = client.post(root + "/steps/generation", json={"revision": work["revision"],
            "question": "용지 걸림", "config": {"op": "mock", "params": {"model": "mock"}}})
        assert generated.is_success, generated.text
        work = generated.json()["work"]
        answer = client.get(root + "/steps/generation").json()["result"]
        trace_id = answer["trace_id"]
        request = {"revision": work["revision"], "config": {"op": "pymupdf"}}
        queued = client.post(root + "/steps/parse/start", json=request).json()
        assert "job_id" in queued
    with as_owner(B):
        assert work["work_id"] in {item["work_id"] for item in client.get("/api/rag-work").json()}
        viewed = client.get(root)
        assert viewed.is_success and viewed.json()["can_edit"] is False
        assert client.get(root + "/pages/2/image").is_success
        for stage in ("parse", "chunking", "embed", "generation", "query"):
            assert client.get(root + f"/steps/{stage}").is_success
            assert client.get(root + f"/steps/{stage}/config").is_success
        assert client.get(root + "/steps/query/last-answer").is_success
        assert client.get(f"/api/traces/{trace_id}").is_success
        assert client.get(f"/api/learning/traces/{trace_id}").is_success
        assert trace_id in {item["trace_id"] for item in client.get("/api/traces").json()}
        for stage, ref in (("pdf", parsed), ("chunking", chunks), ("embedding", embedded)):
            assert ref["record_id"] in {item["record_id"] for item in client.get(f"/api/data/versions/{stage}").json()["records"]}
            result_path = "/api/labs/history/pdf/result" if stage == "pdf" else f"/api/data/versions/{stage}/result"
            assert client.get(result_path, params=ref).is_success
            route = client.get("/api/learning/journey", params={"stage": stage, **ref})
            assert route.is_success and route.json()["available"]
        embed_detail = client.get(root + "/steps/embed").json()["result"]
        journey = client.get("/api/learning/journey", params={"stage": "embedding", "kind": "work", "record_id": embed_detail["attempt_id"]})
        assert journey.is_success and journey.json()["available"]
        compare = client.get("/api/learning/journey/compare", params={"stage": "embedding", **embedded,
            "previous_kind": "work", "previous_id": embed_detail["attempt_id"]})
        assert compare.is_success
        exported = client.get("/api/exports/bundle", params={"items": f"work:{work['work_id']}"})
        assert exported.is_success and exported.content.startswith(b"PK")
        for suffix in ("", "/start"):
            assert client.post(root + "/steps/parse" + suffix, json=request).status_code == 404
        assert client.put(root + "/steps/parse/config", json=request).status_code == 404
        assert client.post(root + "/steps/query/preview", json={**request, "question": "용지"}).status_code == 404
        assert client.post(root + f"/jobs/{queued['job_id']}/cancel").status_code == 404
        assert client.post(root + "/mcp-snapshots", json={"revision": work["revision"]}).status_code == 404
        copied = client.post(root + "/comparison", json={"revision": work["revision"]})
        assert copied.is_success and copied.json()["can_edit"] and copied.json()["created_by"] == B
        reused = use_result(client, create_work(client), "embed", embedded)
        assert reused["completed"] == ["parse", "chunking", "embed"]
        assert client.get(root).json()["revision"] == work["revision"]
    with as_owner(A):
        cancelled = client.post(root + f"/jobs/{queued['job_id']}/cancel")
        assert cancelled.is_success and cancelled.json()["status"] == "cancelled"
        assert not run_next("steps")


def test_api_private_keys_connections_and_import_history_stay_scoped(lab_env, set_env, as_owner):
    from app.api.main import app
    from app.remote_sync import service
    from app.storage import api_keys, db
    from app.storage.models import RemoteImport

    set_env(RAG_IMPORTS_ENABLED="1")
    client = TestClient(app)
    with as_owner(A):
        key_a = client.post("/api/api-key").json()["key"]
        saved = client.put("/api/remote-sync/settings", json={"url": "https://remote.example.test", "device": "A 장비", "key": key_a})
        assert saved.is_success and key_a not in saved.text
    db.add(RemoteImport(import_id="import-a", owner=A, created_at="2026-11-26", status="done", manifest={}))
    with as_owner(B):
        assert client.get("/api/api-key", params={"owner": A}).json()["exists"] is False
        key_b = api_keys.issue(B)["key"]
        # B의 키가 있어도 키 원문이나 A의 키 상태를 돌려주지 않는다.
        info = client.get("/api/api-key").json()
        assert key_a not in json.dumps(info) and key_b not in json.dumps(info)
        remote = client.get("/api/remote-sync/settings", params={"owner": A})
        assert remote.json()["configured"] is False and "A 장비" not in remote.text
        assert client.delete("/api/remote-sync/settings").is_success
        headers = {"Authorization": f"Bearer {key_b}"}
        assert client.get("/api/imports", headers=headers).json() == []
        assert client.get("/api/imports/import-a", headers=headers).status_code == 404
        assert client.delete("/api/imports/import-a", headers=headers).status_code == 404
        assert client.delete("/api/api-key").status_code == 204
    assert api_keys.lookup(key_a)["owner"] == A
    assert service.get_import("import-a", A)["owner"] == A
    with as_owner(A):
        assert client.get("/api/remote-sync/settings").json()["configured"] is True


def test_team_export_reuses_lineage_without_sharing_import_control(lab_env, test_cfg, monkeypatch, set_env):
    from app.remote_sync import bundle, service
    from app.storage import api_keys
    from app.workers import queue
    from tests.test_remote_sync import import_path, target_env

    monkeypatch.setattr(records, "baseline_config", lambda: test_cfg)
    work = records.create(records.WorkRequest(source_file="sample_manual.pdf"), A)
    work_id = work["work_id"]
    for stage in ("parse", "chunking", "embed", "generation"):
        current = records.get_record(work_id, A)
        steps.run(work_id, A, stage, steps.StepRequest(revision=current["revision"],
            config=current["state"]["configs"][stage], question="용지 걸림" if stage == "generation" else None), None)
    # 작업 큐에 저장된 키와 개인 API 키는 결과 묶음에 포함하지 않는다.
    private_key = api_keys.issue(A)["key"]
    queue.enqueue(queue.WORK_STEP, {}, A, key="sk-private-team-owner", work_id=work_id, stage="parse")
    path = lab_env / "team-work.zip"
    manifest = bundle.export_bundle([f"work:{work_id}"], B, path)
    assert manifest.uploader.owner == B
    assert {"work", "output", "index", "trace", "work_trace"} <= {item.kind for item in manifest.items}
    _, data = bundle.read_bundle(path)
    result_json = json.dumps([value for value in data.values() if isinstance(value, dict)])
    assert private_key not in result_json and "sk-private-team-owner" not in result_json
    assert all("credential" not in value.get("record", {}) for value in data.values() if isinstance(value, dict))
    target_env(lab_env, set_env)
    receipt = import_path(path, A)
    assert records.get_work(work_id, B)["can_edit"] is False
    origin = service.provenance("work", work_id, B)
    assert origin["uploader"] == A
    with pytest.raises(NoResultFound):
        service.get_import(receipt["import_id"], B)
    with pytest.raises(NoResultFound):
        service.delete_import(receipt["import_id"], B)
    assert service.get_import(receipt["import_id"], A)["status"] == "done"
