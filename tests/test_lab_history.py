from fastapi.testclient import TestClient


def test_data_pages_reopen_saved_previews_and_archived_runs(lab_env, test_cfg, monkeypatch):
    from app.api import web
    from app.api.main import app
    from app.pipeline.offline import build_index
    from app.pipeline.online import run_query

    client = TestClient(app)
    config = test_cfg.model_dump()
    version = build_index(test_cfg).index_version
    archived = run_query("토너 교체", test_cfg, version, generate=False)
    cases = [
        ("pdf", {"filename": "sample_manual.pdf", "page": 3}, "page"),
        ("chunking", {"filename": "sample_manual.pdf", "page": 3, "chunking": config["chunking"]}, "by_level"),
        ("embedding", {"texts": ["토너", "드럼"], "embed": {"op": "hash", "params": {"dim": 8}}}, "vectors"),
        ("retrieval", {"config": config, "index_version": version, "question": "용지 걸림"}, "retrieval"),
    ]
    saved = {}
    for stage, request, field in cases:
        reply = client.post(f"/api/labs/{stage}", json=request)
        assert reply.is_success, reply.text
        payload = reply.json()
        record_id = saved[stage] = payload["history_id"]
        path = f"/api/labs/history/{stage}"
        records = client.get(path).json()["records"]
        assert records[0]["record_id"] == record_id
        snapshot = client.get(f"{path}/result", params={"kind": "preview", "record_id": record_id}).json()
        assert snapshot["result"][field] and snapshot["result"][field] == payload[field]
        if stage in {"pdf", "chunking"}:
            assert snapshot["result"]["image"].startswith("data:image/png;base64,")

    history = client.get("/api/labs/history/pdf").json()["records"]
    archive = next(record for record in history if record["kind"] == "archive")
    page = client.get("/api/labs/history/pdf/result",
                      params={"kind": "archive", "record_id": archive["record_id"], "pdf_page": 3}).json()
    assert page["page_count"] == 5 and "TS-05" in page["result"]["page"]["text"]
    archived_search = client.get("/api/labs/history/retrieval/result",
                                 params={"kind": "archive", "record_id": archived["run_id"]}).json()
    assert archived_search["result"]["retrieval"] == archived["retrieval"]

    monkeypatch.setattr(web, "current_owner", lambda request: "another-member")
    for stage, record_id in saved.items():
        path = f"/api/labs/history/{stage}"
        assert all(record["kind"] != "preview" for record in client.get(path).json()["records"])
        assert client.get(f"{path}/result", params={"kind": "preview", "record_id": record_id}).status_code == 404


def test_history_retains_work_attempts_after_downstream_invalidation(lab_env, monkeypatch):
    from app.api import web
    from app.api.main import app
    from app.storage import db

    client = TestClient(app)
    root = "/api/rag-work"
    specs = client.get(f"{root}/catalog").json()["workflow"]
    settings = {item["key"]: item["config"] for item in specs}
    work = client.post(root, json={"source_file": "sample_manual.pdf", "question": "무선 설정"}).json()
    work_path = f"{root}/{work['work_id']}"
    for revision, stage in enumerate(("parse", "chunking", "embed", "parse")):
        reply = client.post(f"{work_path}/steps/{stage}", json={"revision": revision, "config": settings[stage]})
        assert reply.is_success, reply.text
    assert reply.json()["work"]["completed"] == ["parse"]

    history = "/api/labs/history"
    pdf_history = client.get(f"{history}/pdf").json()["records"]
    assert len(pdf_history) == 2 and pdf_history[0]["record_id"] != pdf_history[1]["record_id"]
    chunk_id = client.get(f"{history}/chunking").json()["records"][0]["record_id"]
    query = {"kind": "work", "record_id": chunk_id, "pdf_page": 3}
    original = client.get(f"{history}/chunking/result", params=query).json()
    assert original["result"]["rows"] and "TS-05" in original["result"]["pdf"]["text"]
    db.get_conn().execute("UPDATE rag_work_outputs SET inputs=NULL WHERE attempt_id=?", (chunk_id,))
    assert client.get(f"{history}/chunking/result", params=query).json() == original
    embed_id = client.get(f"{history}/embedding").json()["records"][0]["record_id"]
    vectors = client.get(f"{history}/embedding/result", params={"kind": "work", "record_id": embed_id}).json()["result"]
    assert vectors["rows"] and vectors["rows"][0]["chunk"]["pdf_pages"]

    monkeypatch.setattr(web, "current_owner", lambda request: "another-member")
    assert client.get(f"{history}/chunking").json()["records"] == []
    assert client.get(f"{history}/chunking/result", params=query).status_code == 404
