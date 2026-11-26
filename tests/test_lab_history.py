from fastapi.testclient import TestClient


def test_data_pages_reopen_archived_runs(lab_env, test_cfg):
    from app.api.main import app
    from app.pipeline.offline import build_index
    from app.pipeline.online import run_query

    client = TestClient(app)
    version = build_index(test_cfg).index_version
    archived = run_query("토너 교체", test_cfg, version, generate=False)

    pdf_versions = client.get("/api/data/versions/pdf").json()["records"]
    archive = next(record for record in pdf_versions if record["kind"] == "archive")
    page = client.get("/api/labs/history/pdf/result",
                      params={"kind": "archive", "record_id": archive["record_id"], "pdf_page": 3}).json()
    assert page["page_count"] == 5 and "TS-05" in page["result"]["page"]["text"]
    archived_search = client.get("/api/labs/history/retrieval/result",
                                 params={"kind": "archive", "record_id": archived["run_id"]}).json()
    assert archived_search["result"]["retrieval"] == archived["retrieval"]
    archive_detail = client.get("/api/data/versions/search/result",
                                params={"kind": "archive", "record_id": archived["run_id"]}).json()
    assert archive_detail["settings"]["retrieval"] == archived["config"]["retrieval"]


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

    def versions(stage):
        return [row for row in client.get(f"/api/data/versions/{stage}").json()["records"] if row["kind"] == "work"]

    pdf_history = versions("pdf")
    assert len(pdf_history) == 2 and pdf_history[0]["record_id"] != pdf_history[1]["record_id"]
    chunk_id = versions("chunking")[0]["record_id"]
    query = {"kind": "work", "record_id": chunk_id, "pdf_page": 3}
    original = client.get(f"{history}/chunking/result", params=query).json()
    assert original["result"]["rows"] and "TS-05" in original["result"]["pdf"]["text"]
    assert original["parents"] == [{"stage": "pdf", "kind": "work", "record_id": pdf_history[1]["record_id"]}]
    embed_id = versions("embedding")[0]["record_id"]
    vectors = client.get(f"{history}/embedding/result", params={"kind": "work", "record_id": embed_id}).json()["result"]
    assert vectors["rows"] and vectors["rows"][0]["chunk"]["pdf_pages"]

    with as_owner("another-member"):
        assert versions("chunking")[0]["record_id"] == chunk_id
        assert client.get(f"{history}/chunking/result", params=query).status_code == 200


def test_data_versions_use_immutable_inputs_and_can_be_searched(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.pipeline.offline import build_index
    from app.workers.worker import run_next

    client = TestClient(app)
    prefix = "/api/data/versions"

    def save(stage, **payload):
        reply = client.post(f"{prefix}/{stage}", json=payload)
        assert reply.status_code == 202, reply.text
        job_path = f"{prefix}/jobs/{reply.json()['job_id']}"
        assert client.get(job_path).json()["status"] == "queued"
        with as_owner("another-member"):
            assert client.get(job_path).status_code == 200
        assert run_next()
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

    ready = build_index(test_cfg).index_version
    public_chunk = {"stage": "chunking", "kind": "index", "record_id": ready}
    public_embed = {"stage": "embedding", "kind": "index", "record_id": ready}
    assert read(public_chunk)["parents"][0]["kind"] == "archive"
    assert read(public_embed)["parents"] == [public_chunk]
    archive = read(public_chunk)["parents"][0]
    assert read(archive, pdf_page=3)["settings"]["parse"]["op"] == "pymupdf"
    assert read(save("chunking", source=archive, chunking=test_cfg.chunking.model_dump()))["parents"] == [archive]

    for ref in (chunk, embedding, public_chunk, public_embed):
        method = "bm25" if ref["stage"] == "chunking" else "dense"
        reply = client.post(f"{prefix}/search", json={"stage": ref["stage"], "source": ref, "question": "용지 걸림", "top_k": 2})
        assert reply.is_success, reply.text
        result = reply.json()
        assert result["retrieval"] and all(hit["retrieval_method"] == method for hit in result["retrieval"])
        search = {"stage": "retrieval", "kind": "preview", "record_id": result["history_id"]}
        assert read(search)["parents"] == [ref]

    with as_owner("another-member"):
        assert client.get("/api/labs/history/pdf/result", params=parse).status_code == 200
        copied = client.post(f"{prefix}/chunking", json={"source": parse, "chunking": test_cfg.chunking.model_dump()})
        assert copied.status_code == 202 and run_next()
        copied_job = client.get(f"{prefix}/jobs/{copied.json()['job_id']}").json()
        assert copied_job["status"] == "done" and "result" in copied_job
        assert client.post(f"{prefix}/search", json={"stage": "embedding", "source": embedding, "question": "용지"}).status_code == 200
        assert read(public_embed)["result"]["rows"]
