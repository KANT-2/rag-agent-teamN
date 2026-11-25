from fastapi.testclient import TestClient

from tests.conftest import kst_day

CATALOG = "/api/data/versions/chunking"
JOBS = "/api/data/versions/jobs"
FILENAME = "sample_manual.pdf"
CHUNKING = {"levels": [{"steps": [{"op": "fixed", "params": {"size": 55, "overlap": 6}}]}]}


def _post(client, path, payload, status):
    response = client.post(path, json=payload)
    assert response.status_code == status, response.text
    return response.json()


def _get(client, path=CATALOG, **query):
    response = client.get(path, params=query)
    assert response.is_success, response.text
    return response.json()


def _parse(client, op="pymupdf"):
    from app.workers.worker import run_next

    job = _post(client, "/api/data/versions/pdf", {"filename": FILENAME, "parse": {"op": op}}, 202)
    assert run_next()
    return _get(client, f"{JOBS}/{job['job_id']}")["result"]


def _assert_spans(result):
    assert result["rows"]
    text = result["source_text"]
    for row in result["rows"]:
        assert row["source_file"] == result["filename"]
        assert 0 <= row["char_start"] < row["char_end"] <= len(text)
        assert text[row["char_start"]:row["char_end"]].strip() == row["text"]


def test_chunk_catalog_shows_whole_document_jobs_progress_and_filters(lab_env, as_owner, monkeypatch):
    from app.api.main import app
    from app.experiments import data_versions
    from app.workers.worker import run_next

    client = TestClient(app)
    assert _get(client)["records"] == []
    source = _parse(client)
    job = _post(client, CATALOG, {"source": source, "chunking": CHUNKING}, 202)["job_id"]
    catalog = _get(client)
    assert catalog["active"] and catalog["total"] == 1
    queued = catalog["records"][0]
    assert queued["created_by"] == "local"
    assert queued["filename"] == FILENAME and queued["parser"] == "pymupdf"
    assert queued["version"] == queued["record_id"] == job
    assert queued["parse_version"] == source["record_id"]
    assert queued["source"] == {key: source[key] for key in ("kind", "record_id")}
    assert queued["status"] == "queued" and queued["chunk_count"] is None
    assert queued["progress"]["completed"] == 0
    assert catalog["methods"] == [{"name": "fixed", "label": queued["method"]}]
    assert catalog["parsers"] == [{"name": "pymupdf", "label": queued["parser_label"]}]
    for query in (FILENAME.upper(), job, source["record_id"], queued["method"], queued["parser_label"]):
        assert _get(client, search=query)["records"] == [queued]
    assert _get(client, parser="pdfplumber")["total"] == 0
    assert _get(client, method="recursive")["total"] == 0
    assert _get(client, parser="pymupdf", method="fixed", status="queued")["records"] == [queued]
    with as_owner("another-member"):
        assert _get(client)["records"] == [queued]
        assert client.get(f"{JOBS}/{job}").status_code == 200

    original = data_versions.chunk_document

    def observe_progress(document, pages, config):
        running = _get(client, status="running")
        assert running["records"][0]["progress"] == {"message": "청킹 중", "completed": 1, "total": 3}
        return original(document, pages, config)

    monkeypatch.setattr(data_versions, "chunk_document", observe_progress)
    assert run_next()
    catalog = _get(client)
    assert not catalog["active"] and catalog["records"][0]["progress"]["completed"] == 3
    row = catalog["records"][0]
    result = _get(client, f"{CATALOG}/result", kind="version", record_id=job)
    assert result["parents"] == [source]
    assert row["chunk_count"] == result["total"] > 1
    _assert_spans(result)

    day_start, day_end = kst_day(row["created_at"])
    assert _get(client, created_after=day_start, created_before=day_end)["total"] == 1
    assert _get(client, created_after=day_end)["total"] == 0
    assert client.get(CATALOG, params={"created_after": "2026-11-24T00:00:00Z",
                                      "created_before": "2026-11-23T00:00:00Z"}).status_code == 422


def test_chunk_duplicate_settings_use_exact_owned_parent_and_page_saved_text(lab_env, as_owner, monkeypatch):
    from app.api.main import app
    from app.experiments import data_versions
    from app.workers.worker import run_next

    client = TestClient(app)
    source = _parse(client)
    request = {"source": source, "chunking": CHUNKING}
    first = _post(client, CATALOG, request, 202)["job_id"]
    assert run_next()
    source2 = _parse(client, "pdfplumber")
    assert _post(client, f"{CATALOG}/matches", {**request, "source": source2}, 200)["selected"] is None
    normalized = _get(client)["records"][0]["chunking"]
    assert _post(client, f"{CATALOG}/matches", {**request, "chunking": normalized}, 200)["selected"]["version"] == first
    assert _post(client, f"{CATALOG}/matches", {**request, "chunking": {
        **CHUNKING, "skip_front_matter": False,
    }}, 200)["selected"] is None

    with as_owner("another-member"):
        assert _post(client, f"{CATALOG}/matches", request, 200)["selected"]["record_id"] == first
        assert client.get(f"{CATALOG}/result", params={"kind": "version", "record_id": first}).status_code == 200
        copied = _post(client, CATALOG, request, 202)["job_id"]
        assert run_next()
        done, = _get(client, search="another-member")["records"]
        assert done["version"] == copied and done["status"] == "done" and not done["error"]
        assert done["filename"] == FILENAME and done["parser"] == "pymupdf"

    retry = _post(client, CATALOG, {**request, "chunking": normalized}, 202)["job_id"]
    assert retry != first and run_next()
    assert _post(client, f"{CATALOG}/matches", request, 200)["selected"]["version"] == retry
    assert _get(client, limit=1, offset=1)["records"][0]["version"] == copied
    original = _get(client, f"{CATALOG}/result", kind="version", record_id=first)
    assert original["parents"] == [source]
    assert original["settings"]["parse"]["op"] == "pymupdf"
    _assert_spans(original)
    def should_not_chunk(*args, **kwargs):
        raise AssertionError("Reading a saved version must not re-chunk.")

    monkeypatch.setattr(data_versions, "chunk_document", should_not_chunk)
    page = _get(client, f"{CATALOG}/result", kind="version", record_id=first, offset=1, limit=1)
    assert page["source_text"] == original["source_text"]
    assert page["rows"] == original["rows"][1:2] and page["total"] == original["total"]
    _assert_spans(page)
    assert _get(client, f"{CATALOG}/result", kind="version", record_id=first, include_text=False)["source_text"] is None


def test_chunk_catalog_preserves_work_and_shared_multi_document_lineage(lab_env, test_cfg, as_owner):
    import pymupdf

    from app.api.main import app
    from app.pipeline.offline import build_index

    client = TestClient(app)
    directory = lab_env / "data" / "pdfs"
    second = "second_manual.pdf"
    with pymupdf.open(directory / FILENAME) as pdf:
        pdf[2].insert_text((100, 400), "Second Manual Marker")
        pdf.save(directory / second)
    index = build_index(test_cfg, created_by="index-builder@example.com").index_version
    work = _post(client, "/api/rag-work", {"source_file": FILENAME, "question": "무선 설정"}, 200)["work_id"]
    _post(client, f"/api/rag-work/{work}/steps/parse", {"revision": 0, "config": {"op": "pymupdf"}}, 200)
    _post(client, f"/api/rag-work/{work}/steps/chunking", {"revision": 1, "config": CHUNKING}, 200)

    rows = _get(client, status="done")["records"]
    assert {row["kind"] for row in rows} == {"work", "index"}
    work_row = next(row for row in rows if row["kind"] == "work")
    shared = next(row for row in rows if row["kind"] == "index")
    assert shared["created_by"] == "index-builder@example.com" and work_row["created_by"] == "local"
    assert shared["record_id"] == index and shared["source"] is None and shared["parse_version"] == index
    assert shared["documents"] == [FILENAME, second]
    assert _get(client, search=second)["records"] == [shared]
    work_result = _get(client, f"{CATALOG}/result", kind="work", record_id=work_row["record_id"])
    assert work_result["parents"] == [{"stage": "pdf", **work_row["source"]}]
    assert work_result["settings"]["parse"]["op"] == work_row["parser"] == "pymupdf"
    _assert_spans(work_result)

    with as_owner("another-member"):
        assert _get(client)["records"] == rows
        assert client.get(f"{CATALOG}/result", params={"kind": "work", "record_id": work_row["record_id"]}).status_code == 200
        for filename in shared["documents"]:
            result = _get(client, f"{CATALOG}/result", kind="index", record_id=index, filename=filename)
            assert result["documents"] == [FILENAME, second] and result["filename"] == filename
            assert len(result["parents"]) == 2 and all(parent["kind"] == "archive" for parent in result["parents"])
            assert ("Second Manual Marker" in result["source_text"]) == (filename == second)
            _assert_spans(result)
