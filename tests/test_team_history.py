import copy
import json
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.conftest import write_dataset


def test_db_names_relabel_existing_records_and_search(lab_env, as_owner):
    from app.api.main import app
    from app.identity import save
    client = TestClient(app)
    with as_owner("member-a@example.test"):
        work = client.post("/api/rag-work", json={"source_file": "sample_manual.pdf"}).json()
        parse = client.post("/api/data/versions/pdf", json={"filename": "sample_manual.pdf", "parse": {"op": "pymupdf"}}).json()
        assert client.put("/api/team-members/me", json={"display_name": "작성자 가"}).is_success
    with as_owner("member-b@example.test"):
        save("member-b@example.test", "작성자 나")
        listed = client.get("/api/data/versions/pdf", params={"search": "작성자 가"}).json()["records"]
        assert len(listed) == 1 and listed[0]["record_id"] == parse["job_id"]
        assert listed[0]["created_by_name"] == "작성자 가" and listed[0]["created_by"] == "member-a@example.test"
        assert client.get("/api/rag-work", params={"search": "작성자 가"}).json()[0]["work_id"] == work["work_id"]
        assert client.put("/api/team-members/me", json={"display_name": "작성자 나 변경"}).is_success
    with as_owner("member-a@example.test"):
        assert client.get("/api/team-members/me").json()["display_name"] == "작성자 가"
        assert client.put("/api/team-members/me", json={"display_name": "작성자 가 변경"}).is_success
    assert client.get("/api/rag-work", params={"search": "작성자 가 변경"}).json()[0]["created_by_name"] == "작성자 가 변경"


def test_local_work_registration_preserves_vectors_lineage_and_never_executes(lab_env, test_cfg, as_owner, monkeypatch):
    from app.api.main import app
    from app.experiments.transfer import export
    from app.identity import save
    from app.storage import db
    from app.storage.models import Job, RagWork
    from tests.test_workbench_sources import create_work, data_chain, use_result
    client = TestClient(app)
    parsed, chunks, embedded = data_chain(client, "sample_manual.pdf", test_cfg.chunking.model_dump())
    work = use_result(client, create_work(client), "embed", embedded)
    original = client.get(f"/api/rag-work/{work['work_id']}/steps/embed", params={"preview": True}).json()["result"]
    bundle = export(work_id=work["work_id"])
    assert "credential" not in json.dumps(bundle)
    assert not ({"api_keys", "personal_openai_keys", "team_members", "rag_mcp_credentials"} & set(bundle["tables"]))
    before = db.scalar(select(func.count()).select_from(RagWork))
    def unexpected(*args, **kwargs):
        raise AssertionError("등록 시 모델 호출·파싱·임베딩을 실행하면 안 됩니다.")
    monkeypatch.setattr("app.pipeline.offline.embed_index", unexpected)
    monkeypatch.setattr("app.pipeline.work_steps.parse_document", unexpected)
    with as_owner("member-b@example.test"):
        save("member-b@example.test", "작성자 나")
        registered = client.post("/api/experiment-imports", json=bundle)
        assert registered.status_code == 201, registered.text
        receipt = registered.json()
        imported_id = receipt["works"][0]
        assert imported_id != work["work_id"]
        assert client.get(f"/api/rag-work/{imported_id}").json()["created_by_name"] == "작성자 나"
        result = client.get(f"/api/rag-work/{imported_id}/steps/embed", params={"preview": True})
        assert result.is_success, result.text
        assert result.json()["result"]["rows"][0]["head"] == original["rows"][0]["head"]
        chunk = client.get(f"/api/rag-work/{imported_id}/steps/chunking", params={"preview": True}).json()
        assert chunk["result"]["rows"]
        trace_id = chunk["result"]["trace_id"]
        assert trace_id.startswith("import_") and client.get(f"/api/traces/{trace_id}").is_success
        assert client.get("/api/data/versions/embedding", params={"search": "작성자 나"}).json()["records"]
        assert client.post("/api/experiment-imports", json=bundle).json() == receipt
    assert db.scalar(select(func.count()).select_from(RagWork)) == before + 1
    assert db.scalar(select(func.count()).select_from(Job).where(Job.status.in_(("queued", "running")))) == 0


def test_local_completed_experiment_registers_metrics_and_dataset(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.experiments.transfer import export
    from app.experiments.runner import run_experiment
    client = TestClient(app)
    write_dataset(lab_env, [{"question_id": "q1", "question": "용지 걸림", "gold_pdf_pages": [2]}])
    response = client.post("/api/experiments", json={"name": "로컬 평가", "owner": "local", "dataset": "smoke",
        "config": test_cfg.model_dump(), "hypothesis": "파싱 결과로 근거를 찾는다", "enqueue": False, "generate": False})
    original = response.json()["experiment_id"]
    run_experiment(original)
    bundle = export(experiment_id=original)
    dataset_path = lab_env / "data/eval/smoke.jsonl"
    dataset_path.write_text(dataset_path.read_text() + '\n')
    with as_owner("member-b@example.test"):
        result = client.post("/api/experiment-imports", json=bundle)
        assert result.status_code == 201, result.text
        imported = client.get(f"/api/experiments/{result.json()['experiments'][0]}").json()
        source = client.get(f"/api/experiments/{original}").json()
        assert imported["experiment"]["summary"] == source["experiment"]["summary"]
        assert imported["experiment"]["hypothesis"] == source["experiment"]["hypothesis"]
        assert imported["experiment"]["dataset_name"] != "smoke"
        assert imported["experiment"]["dataset_version"] == source["experiment"]["dataset_version"]
        assert imported["results"][0]["trace_id"] != source["results"][0]["trace_id"]
        assert client.get(f"/api/traces/{imported['results'][0]['trace_id']}").is_success
        rerun = client.post("/api/experiments/plan", json={"base_experiment": imported["experiment"]["experiment_id"],
            "dataset": imported["experiment"]["dataset_name"], "generate": False})
        assert rerun.is_success, rerun.text
        from app.workers.worker import run_next
        assert run_next("team")
        replayed = client.get(f"/api/experiments/{rerun.json()['created'][0]}").json()["experiment"]
        assert replayed["status"] == "done" and replayed["parent_experiment_id"] == imported["experiment"]["experiment_id"]


def test_local_registration_rejects_credentials_and_changed_pdfs(lab_env, test_cfg):
    from app.api.main import app
    from app.experiments.transfer import export
    from tests.test_workbench_sources import create_work
    client = TestClient(app)
    work = create_work(client)
    bundle = export(work_id=work["work_id"])
    bad = copy.deepcopy(bundle)
    bad["tables"]["api_keys"] = []
    assert client.post("/api/experiment-imports", json=bad).status_code == 422
    assert client.get("/api/rag-work").json()[0]["work_id"] == work["work_id"]
    bad = copy.deepcopy(bundle)
    bad["tables"]["rag_work"][0]["state"]["api_key"] = "must-never-persist"
    assert client.post("/api/experiment-imports", json=bad).status_code == 422
    with (lab_env / "data/pdfs/sample_manual.pdf").open("ab") as file:
        file.write(b'changed')
    assert client.post("/api/experiment-imports", json=bundle).status_code == 422
