from fastapi.testclient import TestClient
from sqlalchemy import select


def test_work_traces_are_listed_and_readable_by_teammates(lab_env, as_owner, test_cfg):
    from app.api.main import app
    from app.storage import db
    from app.storage.models import WorkTrace
    from app.pipeline.offline import build_index

    client = TestClient(app)
    build_index(test_cfg)
    shared = {row['trace_id'] for row in client.get('/api/traces').json()}
    assert shared
    with as_owner("alice"):
        work = client.post("/api/rag-work", json={"source_file": "sample_manual.pdf", "question": "Trace 목록의 작업 질문"}).json()
        parse = next(stage["config"] for stage in client.get("/api/rag-work/catalog").json()["workflow"] if stage["key"] == "parse")
        response = client.post(f"/api/rag-work/{work['work_id']}/steps/parse", json={"revision": 0, "config": parse})
        assert response.is_success, response.text
        trace_id = db.scalar(select(WorkTrace.trace_id).where(WorkTrace.work_id == work["work_id"]))
        response = client.get("/api/traces", params={"source": "work", "search": "작업 질문"})
        assert response.is_success and response.headers["X-Total-Count"] == "1"
        trace, = response.json()
        assert trace["trace_id"] == trace_id and trace["question"] == "Trace 목록의 작업 질문"
        assert any(row["trace_id"] == trace_id for row in client.get("/api/traces").json())
        assert client.get(f"/api/traces/{trace_id}").is_success
        assert client.get('/api/traces', params={'trace_id': trace_id}).json()[0]['trace_id'] == trace_id
        assert shared <= {row['trace_id'] for row in client.get('/api/traces').json()}
    with as_owner("bob"):
        assert client.get("/api/traces", params={"source": "work"}).json()[0]["created_by"] == "alice"
        assert client.get(f"/api/traces/{trace_id}").status_code == 200
        assert client.get('/api/traces', params={'trace_id': trace_id}).json()[0]["trace_id"] == trace_id
        assert {row['trace_id'] for row in client.get('/api/traces').json()} == shared | {trace_id}


def test_index_list_and_trace_detail_carry_only_a_reference_to_manual_input(lab_env, test_cfg):
    import hashlib
    import json

    from app.api.main import app
    from app.config import PipelineConfig
    from app.pipeline.offline import build_index

    body = "외부 분석 본문 " * 1000
    content = json.dumps({"pages": [{"source_file": "sample_manual.pdf", "pdf_page": 1, "text": body}]}, ensure_ascii=False)
    ref = {"sha256": hashlib.sha256(content.encode()).hexdigest(), "chars": len(content)}
    cfg = PipelineConfig.model_validate({**test_cfg.model_dump(), "parse": {
        "op": "manual", "params": {"content": content, "unmatched_files": "keep", "extract_images": False}}})
    built = build_index(cfg)

    client = TestClient(app)
    index = next(row for row in client.get("/api/indexes").json() if row["index_version"] == built.index_version)
    assert index["pipeline"]["parse"]["params"]["content_ref"] == ref
    assert "content" not in index["pipeline"]["parse"]["params"]

    response = client.get(f"/api/traces/{built.trace_id}")
    assert response.is_success and body[:200] not in response.text
    assert any(ref["sha256"] in json.dumps(stage["config_snapshot"]) for stage in response.json())
    assert client.get(f"/api/inputs/{ref['sha256']}").json() == {**ref, "text": content}
    assert client.get(f"/api/inputs/{'0' * 64}").status_code == 404


def test_submission_runs_and_traces_are_separate_from_manual(lab_env, test_cfg):
    from app.pipeline.offline import build_index
    from app.pipeline.online import run_query

    index = build_index(test_cfg).index_version
    manual = run_query("직접 질문", test_cfg, index, created_by="member@example.test", generate=False)
    submission = run_query("공식 질문", test_cfg, index, created_by="submission:sub_1", generate=False)
    legacy = run_query("이전 질문", test_cfg, index, generate=False)
    batch = run_query("비교 질문", test_cfg, index, generate=False, experiment_id="exp_fixture")
    from sqlalchemy import update
    from app.storage import db, run_records
    from app.storage.models import Run
    db.execute(update(Run).where(Run.run_id == legacy["run_id"]).values(created_by=None))
    for path, key in (("runs", "run_id"), ("traces", "trace_id")):
        def listing(source, search=""):
            common = dict(limit=5, offset=0, source=source, search=search)
            return (run_records.list_runs("local", experiment_id=None, status="", **common)
                    if path == "runs" else run_records.list_traces("local", errors_only=False, **common))
        direct, total = listing("manual")
        assert total == 2
        assert {row[key] for row in direct} == {manual[key], legacy[key]}
        official, total = listing("submission")
        assert total == 1 and [row[key] for row in official] == [submission[key]]
        assert listing("submission", "직접") == ([], 0)
        experiments, total = listing("experiment")
        assert total == 1 and experiments[0][key] == batch[key]
