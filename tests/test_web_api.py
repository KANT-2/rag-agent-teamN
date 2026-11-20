import base64

import pytest
from fastapi import HTTPException

from app.api import web, workspace
from app.config import ChunkConfig, EmbedConfig
from app.pipeline.offline import build_index


def test_workspace_validates_revision_and_file_type(lab_env, monkeypatch):
    scripts = lab_env / "scripts"
    scripts.mkdir()
    script = scripts / "ask.py"
    script.write_text("answer = 1\n", encoding="utf-8")
    (scripts / "env.py").symlink_to(lab_env / "outside.py")
    configs = lab_env / "configs"
    configs.mkdir()
    (configs / "baseline.yaml").write_text("name: baseline\n", encoding="utf-8")
    monkeypatch.setattr(workspace, "ROOT", lab_env)
    assert workspace.files() == ["scripts/ask.py", "configs/baseline.yaml"]

    original = workspace.read_file("scripts/ask.py")
    with pytest.raises(HTTPException) as bad_syntax:
        workspace.update_file(original["path"], "answer =", original["revision"])
    assert bad_syntax.value.status_code == 422
    assert script.read_text(encoding="utf-8") == original["text"]
    updated = workspace.update_file(original["path"], "answer = 2\n", original["revision"])
    assert updated["revision"] != original["revision"]
    assert script.read_text(encoding="utf-8") == updated["text"]

    with pytest.raises(HTTPException) as stale:
        workspace.update_file(original["path"], "answer = 3\n", original["revision"])
    assert stale.value.status_code == 409
    for denied in (".env", "app/config.py", "scripts/../configs/baseline.yaml", "scripts/env.py"):
        with pytest.raises(HTTPException) as missing:
            workspace.read_file(denied)
        assert missing.value.status_code == 404


def test_web_auth_and_editor_gate(monkeypatch):
    for name in ("LAB_PASSWORD", "LAB_TOKEN", "RAG_PRIVATE_WEB_EDITOR"):
        monkeypatch.delenv(name, raising=False)
    assert web.session() == {"authentication_required": False, "editor_enabled": False}
    with pytest.raises(HTTPException) as disabled:
        web._editor_access()
    assert disabled.value.status_code == 403

    monkeypatch.setenv("LAB_PASSWORD", "test-team")
    assert web.session() == {"authentication_required": True, "editor_enabled": True}
    with pytest.raises(HTTPException) as unauthorized:
        web.browser_access("wrong", None)
    assert unauthorized.value.status_code == 401
    web.browser_access("test-team", None)
    monkeypatch.setenv("LAB_PASSWORD", "팀 비밀번호")
    encoded = base64.b64encode("팀 비밀번호".encode()).decode()
    web.browser_access(None, None, encoded)


def test_web_reads_artifacts_and_lab_data(lab_env, test_cfg):
    index = build_index(test_cfg)
    assert web.overview()["documents"] == 1
    # manifest, chunks, vectors, vector_manifest, repr(인덱스별 색인 텍스트), docs(문서 원문)
    assert len(web.artifacts("indexes", limit=50, offset=0)) == 6
    vectors = f"indexes/{index.index_version}/vectors.npy"
    artifact = web.artifact_item(vectors, row=1)
    assert artifact["shape"] == [index.chunk_count, index.embedding_dim]
    assert len(artifact["data"]) == index.embedding_dim
    assert web.artifact_download(vectors).body.startswith(b"\x93NUMPY")
    with pytest.raises(HTTPException) as out_of_range:
        web.artifact_item(vectors, row=index.chunk_count + 1)
    assert out_of_range.value.status_code == 416

    filename = web.documents()[0]
    doc = web.document_page(filename, 2)
    assert doc["page"].pdf_page == 2
    assert base64.b64decode(doc["image"].split(",", 1)[1]).startswith(b"\x89PNG")
    chunks = web.preview_chunks(web.ChunkPreview(filename=filename, chunk=ChunkConfig(), page=2))
    assert chunks["chunks"]
    embedding = web.preview_embeddings(web.EmbeddingPreview(texts=["토너", "드럼"], embed=EmbedConfig(provider="hash")),
                                       None)
    assert len(embedding["similarity"]) == 2


def test_run_and_trace_lists_filter_by_source_search_and_page(lab_env, test_cfg):
    from fastapi import Response

    from app.api import main
    from app.pipeline.online import run_query
    from app.storage import db

    iv = build_index(test_cfg).index_version
    manual = run_query("MFC-B200DW 용지 걸림", test_cfg, iv, generate=False)
    batch = run_query("토너 교체 방법", test_cfg, iv, generate=False)
    db.get_conn().execute("UPDATE runs SET experiment_id='exp_x' WHERE run_id=?", (batch["run_id"],))

    response = Response()
    assert [r["run_id"] for r in main.runs(response, source="manual")] == [manual["run_id"]]
    assert response.headers["X-Total-Count"] == "1"
    assert [r["run_id"] for r in main.runs(Response(), source="experiment")] == [batch["run_id"]]
    assert [r["run_id"] for r in main.runs(Response(), search="토너")] == [batch["run_id"]]
    page = Response()
    assert len(main.runs(page, limit=1, offset=1)) == 1 and page.headers["X-Total-Count"] == "2"

    listed = web.traces(Response(), source="manual")
    assert [t["trace_id"] for t in listed] == [manual["trace_id"]]
    assert listed[0]["question"] == "MFC-B200DW 용지 걸림" and listed[0]["total_ms"] > 0 and listed[0]["has_error"] == 0
    assert [t["trace_id"] for t in web.traces(Response(), source="experiment")] == [batch["trace_id"]]
    assert [t["stage_type"] for t in web.traces(Response(), source="index")] == ["offline"]
    assert web.traces(Response(), errors_only=True) == []
    total = Response()
    web.traces(total, limit=1)
    assert total.headers["X-Total-Count"] == "3"
    assert "job_counts" in web.overview()


def test_root_routes_use_same_team_auth_as_api(lab_env, monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.main import app

    monkeypatch.setenv("LAB_PASSWORD", "team-pass")
    monkeypatch.delenv("LAB_TOKEN", raising=False)
    client = TestClient(app)
    # 이전에는 LAB_PASSWORD 만 설정하면 루트 경로가 인증 없이 열려 있었다
    assert client.get("/runs").status_code == 401
    assert client.get("/api/runs").status_code == 401
    assert client.get("/runs", headers={"X-Lab-Password": "team-pass"}).status_code == 200
    encoded = base64.b64encode("team-pass".encode()).decode()
    assert client.get("/runs", headers={"X-Lab-Credential": encoded}).status_code == 200


def test_experiment_config_and_llm_models(lab_env, test_cfg, monkeypatch):
    from app.api import main
    from app.experiments.runner import create_experiment

    import json

    case = {"question_id": "q1", "question": "토너 교체", "gold_source_file": "sample_manual.pdf",
            "gold_pdf_pages": [5], "origin": "smoke"}
    (lab_env / "data" / "eval" / "smoke.jsonl").write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8")
    exp_id = create_experiment("cfg", "t", test_cfg, "smoke")
    assert main.experiment_config(exp_id)["chunking"]["levels"][0]["steps"][-1]["params"]["size"] == 200
    with pytest.raises(HTTPException):
        main.experiment_config("exp_missing")
    monkeypatch.setenv("OPENAI_MODEL", "model-a")
    monkeypatch.setenv("OPENAI_MODEL_B", "model-b")
    assert web.llm_models() == {"default": "model-a", "options": ["model-a", "model-b"]}
