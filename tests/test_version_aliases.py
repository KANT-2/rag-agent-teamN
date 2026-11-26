from shutil import copyfile

from fastapi.testclient import TestClient


def test_aliases_search_matches_clear_and_owner_isolation(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.workers.worker import run_next

    client = TestClient(app)
    root = "/api/data/versions"

    def save(stage, request):
        path = f"{root}/{stage}" + ("/jobs" if stage == "search" else "")
        response = client.post(path, json={**request, "alias": f"생성 {stage} 이름"})
        assert response.status_code == 202, response.text
        queued = client.get(f"{root}/{stage}").json()["records"][0]
        assert queued["alias"] == f"생성 {stage} 이름"
        assert run_next()
        row, = client.get(f"{root}/{stage}").json()["records"]
        assert row["alias"] == f"생성 {stage} 이름"
        return row

    parse_req = {"filename": "sample_manual.pdf", "parse": {"op": "pymupdf"}}
    parsed = save("pdf", parse_req)
    ref = lambda row: {"kind": row["kind"], "record_id": row["record_id"]}
    chunk_req = {"source": ref(parsed), "chunking": test_cfg.chunking.model_dump()}
    chunked = save("chunking", chunk_req)
    embed_req = {"source": ref(chunked), "embed": {"op": "hash", "params": {"dim": 8}}}
    embedded = save("embedding", embed_req)
    search_req = {"source": ref(chunked), "stage": "chunking", "question": "용지 걸림"}
    searched = save("search", search_req)

    for stage, row, request in [("pdf", parsed, parse_req), ("chunking", chunked, chunk_req),
                                ("embedding", embedded, embed_req), ("search", searched, search_req)]:
        path = f"{root}/{stage}"
        body = {**ref(row), "filename": row.get("filename"), "alias": f"  운영 {stage} Alpha  "}
        response = client.put(path + "/alias", json=body)
        assert response.is_success, response.text
        alias = body["alias"].strip()
        assert response.json()["alias"] == alias
        listed, = client.get(path, params={"search": f"{stage} ALPHA"}).json()["records"]
        assert listed["record_id"] == row["record_id"] and listed["alias"] == alias
        assert client.post(path + "/matches", json=request).json()["selected"]["alias"] == alias
        with as_owner("another-member"):
            assert client.get(path, params={"search": alias}).json()["records"] == []
            assert client.put(path + "/alias", json={**body, "alias": "다른 팀원의 별칭"}).status_code == 200
            assert client.get(path).json()["records"][0]["alias"] == "다른 팀원의 별칭"
        assert client.get(path).json()["records"][0]["alias"] == alias
        assert client.put(path + "/alias", json={**body, "alias": "a\nb"}).status_code == 422
        assert client.put(path + "/alias", json={**body, "alias": "a" * 121}).status_code == 422
        cleared = client.put(path + "/alias", json={**body, "alias": " "})
        assert cleared.is_success and cleared.json()["alias"] == ""
        assert client.get(path, params={"search": alias}).json()["records"] == []
        automatic, = client.get(path).json()["records"]
        assert automatic["alias"] and automatic["record_id"][-6:] in automatic["alias"]

    from app.config import PipelineConfig
    from app.experiments import setup

    choices = {stage: {**ref(row), "filename": row.get("filename")} for stage, row in
               [("parse", parsed), ("chunking", chunked), ("embed", embedded), ("retrieval", searched)]}
    request = setup.Comparison(name="저장된 버전 비교", questions=["용지 걸림"], a=choices, b={"embed": None})
    pair = setup.create_comparison(request, "local", None)
    config = client.get(f"/api/experiments/{pair['experiments'][0]}/config").json()
    assert config["parse"]["op"] == "pymupdf"
    assert any(index["embedder"]["op"] == "hash" for index in config["indexes"])
    assert PipelineConfig.model_validate(config).chunking == test_cfg.chunking
    other = setup.create_comparison(request, "another-member", None)
    assert other["experiments"] != pair["experiments"]


def test_shared_aliases_are_personal_and_pdf_documents_have_separate_names(lab_env, test_cfg, as_owner):
    from app.api.main import app
    from app.pipeline.offline import build_index

    client = TestClient(app)
    build_index(test_cfg)
    path = "/api/data/versions/pdf"
    row = client.get(path).json()["records"][0]
    body = {"kind": row["kind"], "record_id": row["record_id"], "filename": row["filename"], "alias": "내 공유 매뉴얼"}
    assert client.put(path + "/alias", json=body).is_success
    with as_owner("another-member"):
        assert client.get(path).json()["records"][0]["alias"] not in ("", body["alias"])
        assert client.put(path + "/alias", json={**body, "alias": "다른 이름"}).is_success
    assert client.get(path).json()["records"][0]["alias"] == body["alias"]

    copyfile(lab_env / "data/pdfs/sample_manual.pdf", lab_env / "data/pdfs/second.pdf")
    work = client.post("/api/rag-work", json={"source_files": ["sample_manual.pdf", "second.pdf"]}).json()
    root = f"/api/rag-work/{work['work_id']}"
    config = next(stage["config"] for stage in client.get("/api/rag-work/catalog").json()["workflow"] if stage["key"] == "parse")
    assert client.post(root + "/steps/parse", json={"revision": 0, "config": config}).is_success
    rows = [row for row in client.get(path).json()["records"] if row["kind"] == "work"]
    assert len(rows) == 2 and rows[0]["record_id"] == rows[1]["record_id"]
    for index, row in enumerate(rows):
        body = {"kind": row["kind"], "record_id": row["record_id"], "filename": row["filename"], "alias": f"문서 {index}"}
        assert client.put(path + "/alias", json=body).is_success
        selected, = client.get(path, params={"search": body["alias"]}).json()["records"]
        assert selected["filename"] == row["filename"]
