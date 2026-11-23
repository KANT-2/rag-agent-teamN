from fastapi.testclient import TestClient


def test_data_pages_reopen_saved_previews_and_archived_runs(lab_env, test_cfg, as_owner):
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
    archive_detail = client.get("/api/data/versions/search/result",
                                params={"kind": "archive", "record_id": archived["run_id"]}).json()
    assert archive_detail["settings"]["retrieval"] == archived["config"]["retrieval"]
    preview_detail = client.get("/api/data/versions/search/result",
                                params={"kind": "preview", "record_id": saved["retrieval"]}).json()
    assert preview_detail["settings"]["retrieval"] == preview_detail["search"]["config"]["retrieval"]

    with as_owner("another-member"):
        for stage, record_id in saved.items():
            path = f"/api/labs/history/{stage}"
            assert all(record["kind"] != "preview" for record in client.get(path).json()["records"])
            assert client.get(f"{path}/result", params={"kind": "preview", "record_id": record_id}).status_code == 404


def test_history_retains_work_attempts_after_downstream_invalidation(lab_env, as_owner):
    from app.api.main import app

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
    assert original["parents"] == [{"stage": "pdf", "kind": "work", "record_id": pdf_history[1]["record_id"]}]
    embed_id = client.get(f"{history}/embedding").json()["records"][0]["record_id"]
    vectors = client.get(f"{history}/embedding/result", params={"kind": "work", "record_id": embed_id}).json()["result"]
    assert vectors["rows"] and vectors["rows"][0]["chunk"]["pdf_pages"]

    with as_owner("another-member"):
        assert client.get(f"{history}/chunking").json()["records"] == []
        assert client.get(f"{history}/chunking/result", params=query).status_code == 404


def test_data_versions_use_immutable_inputs_and_can_be_searched(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.pipeline.offline import build_index
    from app.workers.worker import run_next_job

    client = TestClient(app)
    prefix = "/api/data/versions"

    def save(stage, **payload):
        reply = client.post(f"{prefix}/{stage}", json=payload)
        assert reply.status_code == 202, reply.text
        job_path = f"{prefix}/jobs/{reply.json()['job_id']}"
        assert client.get(job_path).json()["status"] == "queued"
        with as_owner("another-member"):
            assert client.get(job_path).status_code == 404
        assert run_next_job()
        job = client.get(job_path).json()
        assert job["status"] == "done", job
        return job["result"]

    def read(ref, **query):
        reply = client.get(f"/api/labs/history/{ref['stage']}/result", params={**ref, **query})
        assert reply.is_success, reply.text
        return reply.json()

    parse = save("pdf", filename="sample_manual.pdf", parse={"op": "pymupdf", "params": {"extract_images": False}})
    assert "TS-05" in read(parse, pdf_page=3)["result"]["rows"][0]["text"]
    chunk = save("chunking", source=parse, chunking=test_cfg.chunking.model_dump())
    embedding = save("embedding", source=chunk, embed={"op": "hash", "params": {"dim": 8}})
    assert read(chunk)["parents"] == [parse]
    assert read(embedding)["parents"] == [chunk]
    assert read(embedding)["result"]["rows"][0]["dim"] == 8
    # A new parse of the same PDF must never replace the saved input.
    save("pdf", filename="sample_manual.pdf", parse={"op": "pdfplumber", "params": {"extract_images": False}})
    assert read(chunk)["parents"] == [parse]
    assert read(read(chunk)["parents"][0])["settings"]["parse"]["op"] == "pymupdf"
    example = read(chunk)["result"]["rows"][0]
    preview = client.post("/api/labs/embedding", json={
        "texts": [example["text"]], "embed": {"op": "hash", "params": {"dim": 8}},
        "chunk_sources": [{"source": chunk, "chunk_id": example["chunk_id"], "position": 0}],
    })
    assert preview.is_success, preview.text
    preview_ref = {"stage": "embedding", "kind": "preview", "record_id": preview.json()["history_id"]}
    assert read(preview_ref)["parents"] == [chunk]

    ready = build_index(test_cfg).index_version
    public_chunk = {"stage": "chunking", "kind": "index", "record_id": ready}
    public_embed = {"stage": "embedding", "kind": "index", "record_id": ready}
    assert read(public_chunk)["parents"][0]["kind"] == "archive"
    assert read(public_embed)["parents"] == [public_chunk]
    archive = read(public_chunk)["parents"][0]
    assert read(archive, pdf_page=3)["settings"]["parse"]["op"] == "pymupdf"
    assert read(save("chunking", source=archive, chunking=test_cfg.chunking.model_dump()))["parents"] == [archive]

    for ref in (chunk, embedding, preview_ref, public_chunk, public_embed):
        method = "bm25" if ref["stage"] == "chunking" else "dense"
        reply = client.post(f"{prefix}/search", json={"stage": ref["stage"], "source": ref, "question": "용지 걸림", "top_k": 2})
        assert reply.is_success, reply.text
        result = reply.json()
        assert result["retrieval"] and all(hit["retrieval_method"] == method for hit in result["retrieval"])
        search = {"stage": "retrieval", "kind": "preview", "record_id": result["history_id"]}
        assert read(search)["parents"] == [ref]

    with as_owner("another-member"):
        assert client.get("/api/labs/history/pdf/result", params=parse).status_code == 404
        denied = client.post(f"{prefix}/chunking", json={"source": parse, "chunking": test_cfg.chunking.model_dump()})
        assert denied.status_code == 202 and run_next_job()
        denied_job = client.get(f"{prefix}/jobs/{denied.json()['job_id']}").json()
        assert denied_job["status"] == "failed" and "result" not in denied_job
        assert client.post(f"{prefix}/search", json={"stage": "embedding", "source": embedding, "question": "용지"}).status_code == 404
        assert read(public_embed)["result"]["rows"]
