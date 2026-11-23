"""예전 SQLite 파일을 처음 열 때 한 번 적용되는 마이그레이션."""
import json
import sqlite3

import yaml

from app.config import PipelineConfig
from app.storage import db, migrations
from app.storage.artifacts import list_artifacts, read_json, write_json

OLD_INDEX_TABLE = """
CREATE TABLE index_versions (
    index_version TEXT PRIMARY KEY, created_at TEXT NOT NULL, created_by TEXT, dataset_version TEXT NOT NULL,
    parse_config TEXT NOT NULL, chunk_config TEXT NOT NULL, embed_config TEXT NOT NULL,
    chunk_count INTEGER DEFAULT 0, embedding_dim INTEGER DEFAULT 0, status TEXT NOT NULL, trace_id TEXT,
    git_commit_sha TEXT, work_id TEXT, error TEXT)
"""
V1_CONFIG = {"name": "hybrid", "chunk": {"method": "page", "chunk_size": 300, "chunk_overlap": 0},
             "embed": {"provider": "hash", "model": "hash", "dim": 64},
             "retrieval": {"method": "hybrid", "top_k": 5}, "rerank": {"enabled": True},
             "generation": {"provider": "mock", "model": "mock"}}


def test_first_connection_imports_artifact_files_left_from_file_storage(lab_env):
    path = "runs/run_old.json"
    original = lab_env / "artifacts" / path
    original.parent.mkdir(parents=True)
    original.write_text('{"answer": "old"}')
    assert read_json(path)["answer"] == "old"
    assert list_artifacts("runs", "local")[0]["path"] == path
    write_json(path, {"answer": "updated"})
    assert read_json(path)["answer"] == "updated"


def test_v1_configs_are_converted_once_and_v1_indexes_are_retired(lab_env):
    from app.config import get_settings

    path = get_settings().db_path
    old = sqlite3.connect(path)
    old.execute(OLD_INDEX_TABLE)
    v1_index = ({"parser": "pymupdf"}, {"method": "page", "chunk_size": 300}, {"provider": "hash", "dim": 64})
    v2_index = {"version": 2, "chunking": PipelineConfig().chunking.model_dump(),
                "indexes": [ix.model_dump() for ix in PipelineConfig().indexes]}
    for iv, (parse, chunk, embed) in (("idx_v1", v1_index), ("idx_v2", ({"op": "pymupdf", "params": {}}, v2_index, {}))):
        old.execute("INSERT INTO index_versions (index_version, created_at, dataset_version, parse_config, chunk_config,"
                    " embed_config, status) VALUES (?, 't', 'ds', ?, ?, ?, 'ready')",
                    (iv, json.dumps(parse), json.dumps(chunk), json.dumps(embed)))
    old.execute("CREATE TABLE experiments (experiment_id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT, "
                "created_at TEXT NOT NULL, config_yaml TEXT NOT NULL, pipeline_config_hash TEXT NOT NULL, "
                "status TEXT NOT NULL DEFAULT 'created')")
    old.execute("INSERT INTO experiments VALUES ('exp_old', 'old', 't', 't', ?, 'h', 'done')", (yaml.safe_dump(V1_CONFIG),))
    old.commit()
    old.close()

    conn = db.get_conn()
    assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.LATEST
    rows = {r["index_version"]: r for r in db.query("SELECT * FROM index_versions", json_cols=("pipeline",))}
    assert "chunk_config" not in rows["idx_v1"]
    assert rows["idx_v1"]["status"] == "retired" and rows["idx_v2"]["status"] == "ready"
    assert [s["op"] for s in rows["idx_v1"]["pipeline"]["chunking"]["levels"][0]["steps"]] == ["split_pages", "recursive"]
    assert rows["idx_v2"]["pipeline"]["chunking"] == v2_index["chunking"]
    stored = conn.execute("SELECT config_yaml FROM experiments").fetchone()[0]
    cfg = PipelineConfig.from_yaml_str(stored)
    stage = cfg.retrieval[0]
    assert [r.op for r in stage.retrievers] == ["dense", "bm25"] and stage.fuse.op == "rrf"
    assert [s.op for s in cfg.post] == ["rerank"] and cfg.generation.op == "mock"


def test_v3_version_jobs_gain_progress_without_losing_saved_jobs(lab_env):
    conn = db.get_conn()
    conn.execute("INSERT INTO data_version_jobs (job_id, owner, stage, request, status, created_at) "
                 "VALUES ('ver_old', 'local', 'pdf', '{}', 'queued', 't')")
    conn.execute("ALTER TABLE data_version_jobs DROP COLUMN progress")
    conn.execute("PRAGMA user_version = 3")

    migrations.migrate(conn)

    assert conn.execute("PRAGMA user_version").fetchone()[0] == migrations.LATEST
    assert dict(conn.execute("SELECT job_id, status, progress FROM data_version_jobs").fetchone()) == {
        "job_id": "ver_old", "status": "queued", "progress": None,
    }
