import base64
from shutil import copyfile

import numpy as np
from fastapi.testclient import TestClient

from tests.test_workbench_sources import create_work, data_chain, use_result


def test_saved_vectors_publish_to_shared_index_with_reusable_parsing(lab_env, test_cfg, monkeypatch, as_owner):
    from app.api.main import app
    from app.experiments import data_versions, lab_history
    from app.pipeline import offline
    from app.pipeline.index_store import load_index
    from app.workers.worker import run_next

    client = TestClient(app)
    copyfile(lab_env / "data/pdfs/sample_manual.pdf", lab_env / "data/pdfs/second_manual.pdf")
    refs = [data_chain(client, filename, test_cfg.chunking.model_dump())[2]
            for filename in ("sample_manual.pdf", "second_manual.pdf")]
    expected = {}
    for ref in refs:
        payload = lab_history.saved_output("embedding", "local", ref["record_id"], version=True)["payload"]
        values = np.frombuffer(base64.b64decode(payload["vectors_f32"]), dtype="<f4").reshape(-1, 16)
        expected.update(zip(payload["chunk_ids"], values))

    def unexpected(*args, **kwargs):
        raise AssertionError("저장된 파싱·청킹·임베딩을 다시 계산했습니다.")

    monkeypatch.setattr(offline, "parse_document", unexpected)
    monkeypatch.setattr(offline, "chunk_document", unexpected)
    monkeypatch.setattr(offline, "embed_index", unexpected)
    available = client.get("/api/indexes/sources").json()["records"]
    assert {ref["record_id"] for ref in refs} <= {row["record_id"] for row in available}
    response = client.post("/api/indexes/from-results", json={"sources": refs, "alias": "복원 문서 공유"})
    assert response.status_code == 202, response.text
    assert run_next("team")
    job = client.get(f"/api/jobs/{response.json()['job_id']}").json()
    assert job["status"] == "done", job
    version = job["result"]["index_version"]
    assert version in {row["index_version"] for row in client.get("/api/indexes").json()}
    index = load_index(version)
    for chunk in index.units:
        np.testing.assert_array_equal(index.vectors()[chunk.vector_row], expected[chunk.chunk_id])
    paths = data_versions._archive_paths(version)
    assert len(paths) == 2
    with as_owner("another-user"):
        assert {ref["record_id"] for ref in refs} <= {row["record_id"] for row in client.get("/api/indexes/sources").json()["records"]}
        teammate = client.post("/api/indexes/from-results", json={"sources": refs})
        assert teammate.status_code == 202
        assert run_next("team")
        assert client.get(f"/api/jobs/{teammate.json()['job_id']}").json()["status"] == "done"
        assert client.get(f"/api/indexes/{version}/vectors/0").is_success
        for path in paths:
            document, pages, _ = data_versions._parsed(data_versions.VersionRef(kind="archive", record_id=path), "another-user")
            assert document.sha256 and len(pages) == document.page_count
    # Sharing preserves the private versions and uses the same index on retry.
    assert all(lab_history.saved_output("embedding", "local", ref["record_id"], version=True) for ref in refs)
    again = client.post("/api/indexes/from-results", json={"sources": refs}).json()
    assert run_next("team")
    assert client.get(f"/api/jobs/{again['job_id']}").json()["result"]["index_version"] == version
    duplicate = client.post("/api/indexes/from-results", json={"sources": [refs[0], refs[0]]})
    assert duplicate.status_code == 422
    assert client.post("/api/indexes/from-results", json={"sources": [{"kind": "index", "record_id": version}]}).status_code == 422


def test_work_embedding_can_be_shared_without_changing_private_index(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.storage.index_records import get_index_row
    from app.workers.worker import run_next

    client = TestClient(app)
    _, _, embedded = data_chain(client, "sample_manual.pdf", test_cfg.chunking.model_dump())
    work = use_result(client, create_work(client), "embed", embedded)
    result = client.get(f"/api/rag-work/{work['work_id']}/steps/embed").json()["result"]
    original = result["summary"]["index_version"]
    response = client.post("/api/indexes/from-results", json={
        "sources": [{"kind": "work", "record_id": result["attempt_id"]}],
    })
    assert response.status_code == 202, response.text
    assert run_next("team")
    job = client.get(f"/api/jobs/{response.json()['job_id']}").json()
    assert job["status"] == "done", job
    shared = job["result"]["index_version"]
    assert shared != original and get_index_row(original)["work_id"] == work["work_id"]
    assert get_index_row(shared)["work_id"] is None
    with as_owner("another-user"):
        assert client.get(f"/api/indexes/{original}/vectors/0").status_code == 200
        assert client.get(f"/api/indexes/{shared}/vectors/0").is_success


def test_changed_source_pdf_cannot_be_published(lab_env, test_cfg):
    from app.api.main import app

    client = TestClient(app)
    _, _, embedded = data_chain(client, "sample_manual.pdf", test_cfg.chunking.model_dump())
    with (lab_env / "data/pdfs/sample_manual.pdf").open("ab") as stream:
        stream.write(b"\nchanged source")
    response = client.post("/api/indexes/from-results", json={"sources": [embedded]})
    assert response.status_code == 422
