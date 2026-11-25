from datetime import datetime
from shutil import copyfile

from fastapi.testclient import TestClient

from tests.conftest import kst_day

CATALOG = "/api/data/versions/pdf"
PARSE = {"op": "pymupdf", "params": {"extract_images": False}}
SAMPLE = {"filename": "sample_manual.pdf", "parse": PARSE}


def _queue(client, request):
    response = client.post(CATALOG, json=request)
    assert response.status_code == 202, response.text
    return response.json()["job_id"]


def _records(client, **filters):
    response = client.get(CATALOG, params=filters)
    assert response.is_success, response.text
    return response.json()["records"]


def test_pdf_catalog_shows_full_document_jobs_and_filters(lab_env, as_owner, monkeypatch):
    from app.api.main import app
    from app.experiments import data_versions
    from app.workers.worker import run_next

    client = TestClient(app)
    assert _records(client) == []

    job = _queue(client, SAMPLE)
    before = client.get(CATALOG).json()
    assert before["active"] and before["total"] == 1
    row = before["records"][0]
    assert row["created_by"] == "local"
    assert row["filename"] == SAMPLE["filename"] and row["parser"] == PARSE["op"]
    assert datetime.fromisoformat(row["created_at"]).tzinfo is not None
    assert row["status"] == "queued" and row["page_count"] == 5
    assert row["version"] == row["record_id"] == job
    assert row["progress"]["completed"] == 0 and row["progress"]["total"] == 5
    assert _records(client, search=row["parser_label"]) == [row]
    assert _records(client, search=SAMPLE["filename"].upper()) == [row]
    assert _records(client, search=job, status="queued", parser="pymupdf") == [row]
    assert _records(client, parser="pdfplumber") == []
    assert _records(client, status="done") == []

    with as_owner("another-member"):
        assert _records(client) == [row]
        assert client.get(f"/api/data/versions/jobs/{job}").status_code == 200

    original_parse = data_versions.create_parse
    reported = []

    def observe_parse(req, owner, *, record_id, progress):
        def observe_progress(message, completed, total):
            progress(message, completed, total)
            if completed == total:
                running = _records(client, status="running")
                assert len(running) == 1
                assert running[0]["progress"] == {"message": message, "completed": completed, "total": total}
                reported.append(total)

        return original_parse(req, owner, record_id=record_id, progress=observe_progress)

    monkeypatch.setattr(data_versions, "create_parse", observe_parse)
    assert run_next()
    assert reported and set(reported) == {5}
    done = client.get(CATALOG).json()
    assert not done["active"] and done["total"] == 1
    assert done["records"][0]["status"] == "done"
    assert done["records"][0]["progress"]["completed"] == 5
    assert done["parsers"] == [{"name": PARSE["op"], "label": row["parser_label"]}]
    result = client.get("/api/labs/history/pdf/result", params={"kind": "version", "record_id": job, "pdf_page": 5})
    assert result.is_success, result.text
    assert result.json()["result"]["pdf"]["page_count"] == 5
    assert result.json()["result"]["rows"][0]["pdf_page"] == 5

    day_start, day_end = kst_day(row["created_at"])
    assert [row["record_id"] for row in _records(client, created_after=day_start, created_before=day_end)] == [job]
    assert _records(client, created_after=day_end) == []
    invalid = client.get(CATALOG, params={"created_after": "2026-11-24T00:00:00Z", "created_before": "2026-11-23T00:00:00Z"})
    assert invalid.status_code == 422


def test_same_pdf_settings_match_visible_documents_and_allow_reparsing(lab_env, as_owner):
    from app.api.main import app
    from app.workers.worker import run_next

    client = TestClient(app)
    directory = lab_env / "data" / "pdfs"
    for name in ("second_manual.pdf", "private_manual.pdf"):
        copyfile(directory / SAMPLE["filename"], directory / name)
    first = _queue(client, SAMPLE)
    second = _queue(client, {**SAMPLE, "filename": "second_manual.pdf"})
    with as_owner("another-member"):
        teammate = _queue(client, {**SAMPLE, "filename": "private_manual.pdf"})
    for _ in range(3):
        assert run_next()

    request = {**SAMPLE, "parse": {"op": "pymupdf", "params": {"extract_images": False, "extract_tables": False}}}
    response = client.post(f"{CATALOG}/matches", json=request)
    assert response.is_success, response.text
    matches = response.json()
    assert {row["filename"]: row["version"] for row in matches["documents"]} == {
        "sample_manual.pdf": first, "second_manual.pdf": second, "private_manual.pdf": teammate,
    }
    assert matches["selected"]["version"] == first
    options_changed = client.post(f"{CATALOG}/matches", json={
        **SAMPLE, "parse": {"op": "pymupdf", "params": {"extract_images": False, "extract_tables": True}},
    })
    assert options_changed.json()["documents"] == []

    repeat = _queue(client, request)
    assert repeat != first and run_next()
    assert {row["version"] for row in _records(client, search=SAMPLE["filename"])} == {repeat, first}
    assert client.post(f"{CATALOG}/matches", json=request).json()["selected"]["version"] == repeat
    assert _records(client, limit=1)[0]["version"] == repeat
    assert _records(client, limit=1, offset=1)[0]["version"] == teammate


def test_pdf_catalog_includes_shared_archives_and_owned_work(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.pipeline.offline import build_index
    from app.storage.artifacts import write_jsonl

    client = TestClient(app)
    shared = build_index(test_cfg, created_by="index-builder@example.com").index_version
    work = client.post("/api/rag-work", json={"source_file": SAMPLE["filename"], "question": "무선 설정"}).json()
    response = client.post(f"/api/rag-work/{work['work_id']}/steps/parse", json={"revision": 0, "config": PARSE})
    assert response.is_success, response.text

    rows = _records(client, status="done", parser="pymupdf")
    assert {row["kind"] for row in rows} == {"archive", "work"}
    assert all(row["filename"] == SAMPLE["filename"] and row["page_count"] == 5 for row in rows)
    archive = next(row for row in rows if row["kind"] == "archive")
    assert archive["version"] == shared
    assert archive["created_by"] == "index-builder@example.com"
    assert next(row for row in rows if row["kind"] == "work")["created_by"] == "local"
    with as_owner("another-member"):
        assert _records(client) == rows
        legacy_path = "parsed/older_manual__legacy.jsonl"
        write_jsonl(legacy_path, [{"source_file": "older_manual.pdf", "text": "저장된 페이지"}])
        assert {row["record_id"] for row in _records(client)} == {legacy_path, *(row["record_id"] for row in rows)}
        assert next(row for row in _records(client) if row["record_id"] == legacy_path)["created_by"] is None
        assert _records(client, reusable=True) == rows


def test_manual_parse_input_is_not_resent_with_every_listing_or_page(lab_env, as_owner):
    import json

    from app.api.main import app
    from app.workers.worker import run_next

    client = TestClient(app)
    body = "외부 분석 본문 " * 1000
    content = json.dumps({"pages": [{"source_file": SAMPLE["filename"], "pdf_page": page, "text": f"{page}쪽 {body}"}
                                    for page in (1, 2)]}, ensure_ascii=False)
    request = {**SAMPLE, "parse": {"op": "manual", "params": {"content": content, "extract_images": False}}}
    job = _queue(client, request)
    assert run_next()

    listed = _records(client, status="done")[0]
    ref = listed["parse"]["params"]["content_ref"]
    assert "content" not in listed["parse"]["params"] and ref["chars"] == len(content)

    page = client.get("/api/labs/history/pdf/result", params={"kind": "version", "record_id": job, "pdf_page": 2})
    assert page.is_success, page.text
    assert "content" not in page.json()["settings"]["parse"]["params"]
    assert page.json()["settings"]["parse"]["params"]["content_ref"] == ref
    assert page.json()["result"]["rows"][0]["text"].startswith("2쪽 외부 분석 본문")

    # 원문을 다시 붙여 넣은 요청도 같은 참조가 되어 같은 설정으로 찾는다. 실패 버전의 '다시 파싱'은 참조로 다시 실행한다.
    matches = client.post(f"{CATALOG}/matches", json=request).json()
    assert matches["selected"]["version"] == job
    assert matches["selected"]["parse"]["params"]["content_ref"] == ref
    rerun = _queue(client, {**SAMPLE, "parse": listed["parse"]})
    assert run_next() and rerun != job
    assert _records(client, search=rerun)[0]["status"] == "done"
