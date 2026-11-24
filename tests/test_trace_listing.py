from fastapi.testclient import TestClient
from sqlalchemy import select


def test_work_traces_are_listed_searchable_and_owner_scoped(lab_env, as_owner, test_cfg):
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
        assert client.get("/api/traces", params={"source": "work"}).json() == []
        assert client.get(f"/api/traces/{trace_id}").status_code == 404
        assert client.get('/api/traces', params={'trace_id': trace_id}).json() == []
        assert {row['trace_id'] for row in client.get('/api/traces').json()} == shared
