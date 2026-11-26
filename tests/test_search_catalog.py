from fastapi.testclient import TestClient

from tests.conftest import kst_day

SEARCH = "/api/data/versions/search"
VERSIONS = "/api/data/versions"


def test_search_catalog_records_progress_lineage_settings_and_access(lab_env, test_cfg, as_owner, monkeypatch):
    from app.api.main import app
    from app.experiments import data_versions
    from app.workers.worker import run_next

    client = TestClient(app)

    def body(response, status=200):
        assert response.status_code == status, response.text
        return response.json()

    def queue(path, payload):
        return body(client.post(path, json=payload), 202)["job_id"]

    def status(record_id):
        return body(client.get(f"{VERSIONS}/jobs/{record_id}"))

    def save(stage, **payload):
        record_id = queue(f"{VERSIONS}/{stage}", payload)
        assert run_next()
        return status(record_id)["result"]

    def catalog(**filters):
        return body(client.get(SEARCH, params=filters))

    parse = save("pdf", filename="sample_manual.pdf", parse={"op": "pymupdf"})
    chunk = save("chunking", source=parse, chunking=test_cfg.chunking.model_dump())
    embedding = save("embedding", source=chunk, embed={"op": "hash", "params": {"dim": 8}})
    request = {"stage": "chunking", "source": chunk, "question": "  용지 걸림  ", "top_k": 2}
    record_id = queue(f"{SEARCH}/jobs", request)
    row, = catalog(status="queued", source_stage="chunking", method="bm25")["records"]
    assert row["created_by"] == "local"
    assert row["source"] == chunk and row["question"] == request["question"].strip()
    assert row["version"] == record_id and row["progress"]["completed"] == 0
    assert row["request"] == {"top_k": 2, "level": None, "index": None}
    assert catalog(search=chunk["record_id"])["active"]
    assert catalog(method="dense")["total"] == 0
    assert body(client.post(f"{SEARCH}/matches", json=request))["selected"] is None

    search = data_versions.search

    def observe_running(*args, **kwargs):
        assert catalog(status="running")["records"][0]["version"] == record_id
        return search(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(data_versions, "search", observe_running)
        assert run_next()

    ref = status(record_id)["result"]
    assert ref == {"stage": "retrieval", "kind": "preview", "record_id": record_id}
    result = body(client.get(f"{SEARCH}/result", params=ref))
    assert result["source"] == chunk and result["settings"]["top_k"] == 2
    pdf_ref = {key: parse[key] for key in ("kind", "record_id")}
    assert result["pdf_sources"] == {"sample_manual.pdf": pdf_ref}
    hits = result["search"]["retrieval"]
    assert hits and all(hit["retrieval_method"] == "bm25" for hit in hits)
    done, = catalog(status="done")["records"]
    assert done["progress"]["completed"] == 2 and done["hit_count"] == len(hits)
    assert not catalog()["active"]
    assert body(client.post(f"{SEARCH}/matches", json=request))["selected"]["version"] == record_id
    assert body(client.post(f"{SEARCH}/matches", json={**request, "top_k": 1}))["selected"] is None

    dense_id = queue(f"{SEARCH}/jobs", {**request, "stage": "embedding", "source": embedding})
    assert run_next()
    dense = body(client.get(f"{SEARCH}/result", params=status(dense_id)["result"]))
    assert dense["source"] == embedding
    assert dense["pdf_sources"] == {"sample_manual.pdf": pdf_ref}
    dense_hits = dense["search"]["retrieval"]
    assert dense_hits and all(hit["retrieval_method"] == "dense" for hit in dense_hits)
    assert catalog(status="done", source_stage="embedding")["total"] == 1

    created = next(row for row in catalog()["records"] if row["record_id"] == record_id)["created_at"]
    day_start, day_end = kst_day(created)
    assert catalog(created_after=day_start, created_before=day_end)["total"] == 2
    assert catalog(created_after=day_end)["total"] == 0
    assert client.post(f"{SEARCH}/jobs", json={**request, "question": " "}).status_code == 422

    with as_owner("another-member"):
        assert catalog()["total"] == 2
        assert client.get(f"{SEARCH}/result", params=ref).status_code == 200
        copied_id = queue(f"{SEARCH}/jobs", request)
        assert run_next()
        copied, = catalog(search="another-member")["records"]
        assert copied["created_by"] == "another-member"
        assert copied["version"] == copied_id and copied["status"] == "done" and not copied["error"]


def test_search_pdf_links_use_exact_work_and_shared_archive_records(lab_env, test_cfg, as_owner):
    import pymupdf

    from app.api.main import app
    from app.pipeline.offline import build_index

    client = TestClient(app)
    first, second = "sample_manual.pdf", "second_manual.pdf"
    directory = lab_env / "data" / "pdfs"
    with pymupdf.open(directory / first) as pdf:
        pdf[2].insert_text((100, 400), "Second manual marker")
        pdf.save(directory / second)
    index = build_index(test_cfg).index_version

    def search(kind, record_id):
        reply = client.post(SEARCH, json={"stage": "chunking", "source": {"kind": kind, "record_id": record_id},
                                          "question": "용지 걸림", "top_k": 20})
        assert reply.is_success, reply.text
        result = client.get(f"{SEARCH}/result", params={"kind": "preview", "record_id": reply.json()["history_id"]})
        assert result.is_success, result.text
        return result.json()["pdf_sources"]

    work = client.post("/api/rag-work", json={"source_file": first, "question": "용지 걸림"}).json()
    work_path = f"/api/rag-work/{work['work_id']}/steps"
    for revision, stage, config in ((0, "parse", {"op": "pymupdf"}),
                                    (1, "chunking", test_cfg.chunking.model_dump()),
                                    (2, "parse", {"op": "pymupdf"})):
        reply = client.post(f"{work_path}/{stage}", json={"revision": revision, "config": config})
        assert reply.is_success, reply.text
    parse_records = client.get(f"{VERSIONS}/pdf").json()["records"]
    older_parse = [row for row in parse_records if row["kind"] == "work"][1]
    chunk = next(row for row in client.get(f"{VERSIONS}/chunking").json()["records"] if row["kind"] == "work")
    assert search("work", chunk["record_id"]) == {first: {"kind": "work", "record_id": older_parse["record_id"]}}

    with as_owner("other-member"):
        shared = search("index", index)
    assert shared == {name: {"kind": "archive", "record_id": f"parsed/{name.removesuffix('.pdf')}__{index}.jsonl"}
                      for name in (first, second)}
