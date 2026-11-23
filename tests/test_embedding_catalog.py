from fastapi.testclient import TestClient

CATALOG = "/api/data/versions/embedding"
FILENAME = "sample_manual.pdf"
CHUNKING = {"levels": [{"name": "chunk", "steps": [{"op": "fixed", "params": {"size": 55, "overlap": 6}}]}]}
EMBED = {"op": "hash", "params": {"dim": 16}}


def _post(client, path, body, status=200):
    response = client.post(path, json=body)
    assert response.status_code == status, response.text
    return response.json()


def _get(client, path=CATALOG, **query):
    response = client.get(path, params=query)
    assert response.is_success, response.text
    return response.json()


def test_saved_embedding_jobs_keep_exact_chunk_source_and_vectors(lab_env, as_owner, monkeypatch):
    from app.api.main import app
    from app.experiments import data_versions
    from app.workers.worker import run_next_job

    client = TestClient(app)
    parse = _post(client, "/api/data/versions/pdf", {"filename": FILENAME, "parse": {"op": "pymupdf"}}, 202)
    assert run_next_job()
    parse_source = {"kind": "version", "record_id": parse["job_id"]}
    chunk = _post(client, "/api/data/versions/chunking", {"source": parse_source, "chunking": CHUNKING}, 202)
    assert run_next_job()
    source = {"kind": "version", "record_id": chunk["job_id"]}
    body = {"source": source, "embed": EMBED}
    job = _post(client, CATALOG, body, 202)["job_id"]
    queued = _get(client, status="queued")
    assert queued["active"] and queued["total"] == 1
    row = queued["records"][0]
    assert row["record_id"] == job and row["filename"] == FILENAME and row["source"] == source
    assert row["progress"]["completed"] == 0 and row["dimension"] is None
    assert _get(client, search=source["record_id"].upper())["records"] == [row]
    assert _post(client, f"{CATALOG}/matches", body)["selected"] is None

    get_embedder = data_versions.get_embedder

    def observe(*args, **kwargs):
        running = _get(client, status="running")["records"][0]
        assert running["progress"] == {"message": "벡터 생성 중", "completed": 1, "total": 3}
        return get_embedder(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(data_versions, "get_embedder", observe)
        assert run_next_job()

    catalog = _get(client, model="hash-16")
    assert not catalog["active"] and catalog["models"] == ["hash-16"]
    row = catalog["records"][0]
    assert row["progress"]["completed"] == 3 and row["created_at"] == queued["records"][0]["created_at"]
    assert row["status"] == "done" and row["dimension"] == 16 and row["vector_count"] > 1
    normalized = {"source": source, "embed": row["embed"], "level": row["level"]}
    assert _post(client, f"{CATALOG}/matches", normalized)["selected"]["record_id"] == job
    assert _post(client, f"{CATALOG}/matches", body)["selected"]["record_id"] == job
    different = {"source": source, "embed": {"op": "hash", "params": {"dim": 32}}}
    assert _post(client, f"{CATALOG}/matches", different)["records"] == []
    assert _post(client, f"{CATALOG}/matches", {**body, "level": "other"})["records"] == []
    retry = _post(client, CATALOG, body, 202)["job_id"]
    assert retry != job and run_next_job()
    assert [row["record_id"] for row in _post(client, f"{CATALOG}/matches", body)["records"]] == [retry, job]

    def unavailable(*args, **kwargs):
        raise AssertionError("Reading an embedding must use the saved vectors.")

    monkeypatch.setattr(data_versions, "get_embedder", unavailable)
    result_ref = {"kind": "version", "record_id": job}
    result = _get(client, f"{CATALOG}/result", **result_ref, limit=1, offset=1)
    assert result["total"] == row["vector_count"] and result["record"]["sources"] == [source]
    detail = result["rows"][0]
    assert detail["chunk"]["source_file"] == FILENAME and detail["text"] == detail["chunk"]["text"]
    vector = _get(client, f"{CATALOG}/result", **result_ref, vector_row=1)["values"]
    assert detail["head"] == vector[:8] and len(vector) == detail["dimension"] == 16
    assert client.get(f"{CATALOG}/result", params={**result_ref, "vector_row": result["total"]}).status_code == 404
    with as_owner("other-member"):
        assert _get(client)["records"] == []
        assert _post(client, f"{CATALOG}/matches", body)["records"] == []
        assert client.get(f"{CATALOG}/result", params=result_ref).status_code == 404


def test_embedding_catalog_retains_owned_work_shared_indexes_and_legacy_preview(lab_env, test_cfg, as_owner):
    import pymupdf

    from app.api.main import app
    from app.pipeline.offline import build_index

    client = TestClient(app)
    directory = lab_env / "data" / "pdfs"
    with pymupdf.open(directory / FILENAME) as pdf:
        pdf[2].insert_text((100, 400), "Second Manual Marker")
        pdf.save(directory / "second_manual.pdf")
    index = build_index(test_cfg).index_version
    root = "/api/rag-work"
    work = _post(client, root, {"source_file": FILENAME, "question": "무선 설정"})
    path = f"{root}/{work['work_id']}"
    _post(client, f"{path}/steps/parse", {"revision": 0, "config": {"op": "pymupdf"}})
    _post(client, f"{path}/steps/chunking", {"revision": 1, "config": CHUNKING})
    _post(client, f"{path}/steps/embed", {"revision": 2, "config": EMBED})
    legacy = _post(client, "/api/labs/embedding", {"texts": ["wireless setup", "replace toner"], "embed": EMBED})

    rows = {row["kind"]: row for row in _get(client, status="done")["records"]}
    assert set(rows) == {"work", "index", "preview"}
    assert rows["index"]["source"] == {"kind": "index", "record_id": index}
    assert rows["index"]["documents"] == [FILENAME, "second_manual.pdf"]
    assert rows["index"]["model"] == "hash-64" and rows["index"]["indexes"] == ["chunk"]
    assert rows["work"]["model"] == "hash-16" and rows["work"]["source"]["kind"] == "work"
    assert rows["preview"]["filename"] == "텍스트 비교" and rows["preview"]["source"] is None
    assert rows["preview"]["record_id"] == legacy["history_id"]
    assert {row["kind"] for row in _get(client, reusable=True)["records"]} == {"work", "index"}
    for kind, row in rows.items():
        result = _get(client, f"{CATALOG}/result", kind=kind, record_id=row["record_id"], limit=1)
        assert result["rows"][0]["model"] == row["model"]
        assert row["vector_count"] == result["total"]
        assert result["rows"][0]["dimension"] == row["dimension"]
    with as_owner("other-member"):
        assert [row["kind"] for row in _get(client)["records"]] == ["index"]
        for kind in ("work", "preview"):
            assert client.get(f"{CATALOG}/result", params={"kind": kind, "record_id": rows[kind]["record_id"]}).status_code == 404
