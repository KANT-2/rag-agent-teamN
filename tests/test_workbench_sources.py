import base64
import json
from shutil import copyfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tests.conftest import save_version


def create_work(client, *files):
    response = client.post("/api/rag-work", json={"source_files": list(files) or ["sample_manual.pdf"]})
    assert response.is_success, response.text
    return response.json()


def use_result(client, work, stage, *sources, queued=False):
    path = f"/api/rag-work/{work['work_id']}/steps/{stage}"
    response = client.post(path + ("/start" if queued else ""), json={
        "revision": work["revision"], "config": {}, "sources": list(sources),
    })
    assert response.is_success, response.text
    if queued:
        from app.workers.worker import run_next
        assert run_next("steps")
        result = client.get(f"/api/rag-work/{work['work_id']}").json()
        assert result["job"]["status"] == "done", result["job"]
        return result
    return response.json()["work"]


def data_chain(client, filename, chunking):
    parsed = save_version(client, "pdf", filename=filename,
                          parse={"op": "pymupdf", "params": {"extract_images": False}})
    chunks = save_version(client, "chunking", source=parsed, chunking=chunking)
    embedded = save_version(client, "embedding", source=chunks, embed={"op": "hash", "params": {"dim": 16}})
    return parsed, chunks, embedded


def test_saved_results_continue_work_without_parsing_chunking_or_embedding_again(lab_env, test_cfg, monkeypatch):
    from app.api.main import app
    from app.experiments import lab_history
    from app.pipeline import offline, work_steps
    from app.pipeline.index_store import load_index
    from app.storage.artifacts import read_jsonl

    client = TestClient(app)
    parsed, chunks, embedded = data_chain(client, "sample_manual.pdf", test_cfg.chunking.model_dump())

    def unexpected(*args, **kwargs):
        pytest.fail("이미 저장된 파싱·청킹·임베딩을 다시 실행했습니다.")

    monkeypatch.setattr(work_steps, "parse_document", unexpected)
    monkeypatch.setattr(work_steps, "chunk_document", unexpected)
    monkeypatch.setattr(offline, "embed_index", unexpected)
    work = create_work(client)
    root = f"/api/rag-work/{work['work_id']}"
    for stage, ref in zip(("parse", "chunking", "embed"), (parsed, chunks, embedded)):
        available = client.get(f"{root}/steps/{stage}/sources").json()
        assert ref["record_id"] in {row["record_id"] for row in available["records"]}
        work = use_result(client, work, stage, ref, queued=True)
        detail = client.get(f"{root}/steps/{stage}?preview=true").json()
        assert detail["result"]["summary"]["sources"][0]["record_id"] == ref["record_id"]
        assert detail["result"]["rows"]
    assert work["completed"] == ["parse", "chunking", "embed"]
    assert "generation" in work["ready"]
    result = client.get(f"{root}/steps/embed").json()["result"]
    index = load_index(result["summary"]["index_version"])
    original = lab_history.saved_output("embedding", "local", embedded["record_id"], version=True)["payload"]
    vectors = np.frombuffer(base64.b64decode(original["vectors_f32"]), dtype="<f4").reshape(-1, 16)
    expected = dict(zip(original["chunk_ids"], vectors))
    for row in read_jsonl(f"indexes/{index.index_version}/vector_manifest.jsonl"):
        np.testing.assert_array_equal(index.vectors()[row["vector_row"]], expected[row["chunk_id"]])
        assert row["search_text"] == index.by_id[row["chunk_id"]].text
    assert client.get(f"{root}/steps/parse?preview=true&pdf_page=3").json()["result"]["pdf"]["text"]
    assert client.get(f"{root}/steps/chunking?preview=true&pdf_page=3").json()["result"]["rows"]
    generated = client.post(f"{root}/steps/generation", json={"revision": work["revision"],
        "question": "용지 걸림", "config": {"op": "mock", "params": {"model": "mock"}}})
    assert generated.is_success, generated.text
    assert client.get(f"{root}/steps/generation").json()["result"]["summary"]["answer"]
    # 앞 단계를 교체하면 기존 온라인 결과만 무효화하고 과거 답변 기록은 남긴다.
    work = generated.json()["work"]
    work = use_result(client, work, "chunking", chunks)
    assert work["completed"] == ["parse", "chunking"]
    assert client.get(f"{root}/steps/generation").json()["previous_answer"] is True


def test_multiple_pdf_versions_can_be_combined_with_original_lineage(lab_env, test_cfg):
    from app.api.main import app

    copyfile(lab_env / "data/pdfs/sample_manual.pdf", lab_env / "data/pdfs/second_manual.pdf")
    client = TestClient(app)
    chains = [data_chain(client, name, test_cfg.chunking.model_dump())
              for name in ("sample_manual.pdf", "second_manual.pdf")]
    work = create_work(client, "sample_manual.pdf", "second_manual.pdf")
    root = f"/api/rag-work/{work['work_id']}"
    incomplete = client.post(f"{root}/steps/embed", json={"revision": 0, "config": {}, "sources": [chains[0][2]]})
    assert incomplete.status_code == 422
    assert client.get(root).json()["revision"] == 0
    work = use_result(client, work, "embed", *(chain[2] for chain in chains))
    assert work["completed"] == ["parse", "chunking", "embed"]
    for name in work["source_files"]:
        for stage in ("parse", "chunking"):
            detail = client.get(f"{root}/steps/{stage}", params={"preview": True, "filename": name, "pdf_page": 3})
            assert detail.is_success, detail.text
            assert detail.json()["result"]["pdf"]["filename"] == name
    rows = client.get("/api/data/versions/pdf?limit=100").json()["records"]
    assert {row["filename"] for row in rows if row["kind"] == "work"} == set(work["source_files"])
    duplicate = client.post(f"{root}/steps/parse", json={"revision": 1, "config": {},
                                                       "sources": [chains[0][0], chains[0][0]]})
    assert duplicate.status_code == 422
    stale = client.post(f"{root}/steps/parse", json={"revision": 0, "config": {},
                                                   "sources": [chain[0] for chain in chains]})
    assert stale.status_code == 409


@pytest.mark.parametrize("kind", ["work", "index"])
def test_work_and_shared_index_results_can_be_reused(lab_env, test_cfg, kind):
    from app.api.main import app
    from app.pipeline.offline import build_index

    client = TestClient(app)
    if kind == "work":
        original = create_work(client)
        root = f"/api/rag-work/{original['work_id']}"
        settings = {row["key"]: row["config"] for row in client.get("/api/rag-work/catalog").json()["workflow"]}
        for stage in ("parse", "chunking", "embed"):
            response = client.post(f"{root}/steps/{stage}", json={"revision": original["revision"], "config": settings[stage]})
            assert response.is_success, response.text
            original = response.json()["work"]
        record_id = client.get(f"{root}/steps/embed").json()["result"]["attempt_id"]
    else:
        record_id = build_index(test_cfg).index_version
    work = use_result(client, create_work(client), "embed", {"kind": kind, "record_id": record_id})
    assert work["completed"] == ["parse", "chunking", "embed"]
    assert client.get(f"/api/rag-work/{work['work_id']}/steps/embed?preview=true").json()["result"]["rows"]


def test_team_sources_keep_pdf_hash_and_active_job_checks(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.experiments.workbench import jobs

    client = TestClient(app)
    parsed, chunks, _ = data_chain(client, "sample_manual.pdf", test_cfg.chunking.model_dump())
    with as_owner("another-user"):
        work = create_work(client)
        root = f"/api/rag-work/{work['work_id']}"
        assert parsed["record_id"] in {row["record_id"] for row in client.get(f"{root}/steps/parse/sources").json()["records"]}
        response = client.post(f"{root}/steps/parse", json={"revision": 0, "config": {}, "sources": [parsed]})
        assert response.status_code == 200
    work = create_work(client)
    root = f"/api/rag-work/{work['work_id']}"
    first = client.post(f"{root}/steps/chunking/start", json={"revision": 0, "config": {}, "sources": [chunks]})
    assert first.status_code == 202
    assert client.post(f"{root}/steps/parse/start", json={"revision": 0, "config": {}, "sources": [parsed]}).status_code == 409
    assert jobs.run_job(first.json()["job_id"])
    import pymupdf
    with pymupdf.open(lab_env / "data/pdfs/sample_manual.pdf") as pdf:
        pdf[1].insert_text((50, 500), "changed PDF")
        pdf.saveIncr()
    changed = create_work(client)
    response = client.post(f"/api/rag-work/{changed['work_id']}/steps/parse",
                           json={"revision": 0, "config": {}, "sources": [parsed]})
    assert response.status_code == 422 and "원본 PDF" in response.json()["detail"]


def test_per_pdf_manual_inputs_are_combined_and_can_be_rerun(lab_env):
    from app.api.main import app

    copyfile(lab_env / "data/pdfs/sample_manual.pdf", lab_env / "data/pdfs/second_manual.pdf")
    client = TestClient(app)
    sources = []
    files = ("sample_manual.pdf", "second_manual.pdf")
    for number, name in enumerate(files):
        text = f"직접 교정한 문서 {number}의 토너 교체 절차입니다."
        parsed = save_version(client, "pdf", filename=name, parse={"op": "manual", "params": {
            "extract_images": False, "content": json.dumps({"pages": [{"source_file": name, "pdf_page": 2,
                                                                       "text": text}]}, ensure_ascii=False),
        }})
        sources.append(save_version(client, "chunking", source=parsed, chunking={"levels": [{
            "name": "chunk", "steps": [{"op": "manual", "params": {"keep_remaining": False,
                "content": json.dumps({"chunks": [{"source_file": name, "pdf_page": 2, "text": text}]}, ensure_ascii=False)}}],
        }]}))
    work = use_result(client, create_work(client, *files), "chunking", *sources)
    root = f"/api/rag-work/{work['work_id']}"
    for stage, key in (("parse", "pages"), ("chunking", "chunks")):
        config = client.get(f"{root}/steps/{stage}/config").json()["config"]
        step = config if stage == "parse" else config["levels"][0]["steps"][0]
        from app.storage import input_blobs

        assert "content" not in step["params"]
        merged = json.loads(input_blobs.get(step["params"]["content_ref"]))[key]
        assert {row["source_file"] for row in merged} == set(files)
        response = client.post(f"{root}/steps/{stage}", json={"revision": work["revision"], "config": config})
        assert response.is_success, response.text
        work = response.json()["work"]
    result = client.get(f"{root}/steps/chunking?limit=50").json()["result"]
    assert len(result["rows"]) == 2
    assert {row["source_file"] for row in result["rows"]} == set(files)
