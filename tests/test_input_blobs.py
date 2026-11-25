"""직접 입력(manual) 원문은 input_blobs 에 한 번만 저장되고, 설정이 복사되는 곳에는 참조만 남는다."""
from __future__ import annotations

import hashlib
import json

import yaml
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import save_version

MARKER = "원문표지-7c1e"


def _content(marker: str = MARKER, pages=(1, 2)) -> str:
    body = f"{marker} 외부 분석 본문 " * 200
    return json.dumps({"pages": [{"source_file": "sample_manual.pdf", "pdf_page": page, "text": f"{page}쪽 {body}"}
                                 for page in pages]}, ensure_ascii=False)


def _ref(content: str) -> dict:
    return {"sha256": hashlib.sha256(content.encode()).hexdigest(), "chars": len(content)}


def _places_with(raw: str) -> set[str]:
    """DB 의 모든 텍스트·바이트 열에서 원문 JSON 이 (그대로 또는 JSON 문자열 안에 이스케이프되어) 든 '테이블.열'.
    파싱 결과 본문에는 원문의 text 가 들어가므로 표지 문자열이 아니라 원문 JSON 자체의 앞부분으로 찾는다."""
    from app.storage import db

    fragment = raw[:120]
    patterns = (fragment, json.dumps(fragment, ensure_ascii=False)[1:-1])
    found = set()
    with db.session() as current:
        connection = current.connection()
        tables = [row[0] for row in connection.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))]
        for table in tables:
            for column in [row[1] for row in connection.execute(text(f'PRAGMA table_info("{table}")'))]:
                hit = connection.execute(text(f'SELECT 1 FROM "{table}" WHERE instr(CAST("{column}" AS TEXT), :a) > 0 '
                                              f'OR instr(CAST("{column}" AS TEXT), :b) > 0 LIMIT 1'),
                                         {"a": patterns[0], "b": patterns[1]}).first()
                if hit:
                    found.add(f"{table}.{column}")
    return found


def test_blob_is_stored_once_and_written_from_read_or_write_sessions(lab_env):
    from app.storage import db, input_blobs

    first = input_blobs.put("가" * 10)
    assert first == input_blobs.put("가" * 10) == _ref("가" * 10)
    assert input_blobs.get(first) == "가" * 10
    with db.session():  # 저장된 설정을 읽는 도중에 원문이 들어와도 읽기 트랜잭션을 승격하지 않는다
        inside_read = input_blobs.put("나")
    with db.transaction():
        inside_write = input_blobs.put("다")
    assert input_blobs.get(inside_read) == "나" and input_blobs.get(inside_write) == "다"
    assert db.scalar(text("SELECT count(*) FROM input_blobs")) == 3


def test_manual_input_is_stored_once_across_every_saved_config(lab_env, test_cfg):
    from app.api.main import app
    from app.config import PipelineConfig
    from app.pipeline.offline import build_index
    from app.workers.worker import run_next

    client = TestClient(app)
    content = _content()
    parse = {"op": "manual", "params": {"content": content, "extract_images": False}}
    version = save_version(client, "pdf", filename="sample_manual.pdf", parse=parse)
    chunk_content = json.dumps({"chunks": [{"source_file": "sample_manual.pdf", "pdf_page": 2,
                                            "text": f"2쪽 {MARKER} 외부 분석 본문"}]}, ensure_ascii=False)
    save_version(client, "chunking", source=version, chunking={"levels": [{"name": "chunk", "steps": [
        {"op": "manual", "params": {"content": chunk_content, "keep_remaining": True}}]}]})

    work = client.post("/api/rag-work", json={"source_file": "sample_manual.pdf", "question": "토너"}).json()
    step = client.post(f"/api/rag-work/{work['work_id']}/steps/parse", json={"revision": 0, "config": parse})
    assert step.is_success, step.text
    assert client.post("/api/stage-settings", json={"stage": "parse", "name": "외부 분석", "config": parse}).is_success

    cfg = PipelineConfig.model_validate({**test_cfg.model_dump(), "parse": parse})
    assert cfg.parse.params["content_ref"] == _ref(content) and "content" not in cfg.parse.params
    build_index(cfg)
    assert not run_next()

    assert _places_with(content) == _places_with(chunk_content) == {"input_blobs.text"}
    page = client.get("/api/labs/history/pdf/result", params={"kind": "version", "record_id": version["record_id"],
                                                             "pdf_page": 2}).json()
    assert MARKER in page["result"]["rows"][0]["text"]
    assert page["settings"]["parse"]["params"]["content_ref"] == _ref(content)


def test_migration_moves_legacy_inline_inputs_and_keeps_hashes_and_index_reuse(lab_env, test_cfg):
    from app.config import PipelineConfig, index_version_id, stable_hash
    from app.storage import db
    from app.storage.artifacts import read_json, write_json
    from app.storage.models import IndexBuildHead, IndexVersionRecord, Job, Run
    from scripts.migrate_manual_inputs import migrate

    from app import operators

    content = _content()
    # 예전 형식: 기본값을 채운 manual 파라미터에 원문이 그대로 들어 있다.
    legacy_step = {"op": "manual", "params": {**operators.normalize_params("parse", "manual", {"extract_images": False}),
                                              "content": content}}
    cfg = test_cfg.model_dump()
    cfg["parse"] = legacy_step
    old_part = {"parse": legacy_step, "chunking": cfg["chunking"], "indexes": cfg["indexes"]}
    old_key = f"idx_{stable_hash({'cfg': old_part, 'data': 'ds_x'}, 10)}"
    old_yaml = yaml.safe_dump(cfg, allow_unicode=True)
    with db.transaction():
        db.add(Job(job_id="job_legacy", kind="data_version", owner="o", payload={"filename": "a.pdf", "parse": legacy_step,
                   "config_yaml": old_yaml}, status="done", progress={}, created_at="2026-11-01", updated_at="2026-11-01"))
        db.add(IndexVersionRecord(index_version=old_key, created_at="2026-11-01", created_by="o", dataset_version="ds_x",
                                  pipeline=old_part, status="ready", trace_id="tr_x", git_commit_sha="x"))
        db.add(IndexBuildHead(build_key=old_key, index_version=old_key))
        db.add(Run(run_id="run_legacy", trace_id="tr_x", question="q", created_by="o", created_at="2026-11-01",
                   pipeline_config_hash="old", status="ok", result_path="runs/run_legacy.json"))
        write_json("runs/run_legacy.json", {"run_id": "run_legacy", "config": cfg, "config_hash": "old"})

    counted = migrate(dry_run=True)
    assert counted["jobs.payload"] == 2 and counted["index_versions.pipeline"] == 1 and counted["artifacts"] == 1
    assert _places_with(content) == {"jobs.payload", "index_versions.pipeline", "artifacts.payload"}

    migrate()
    assert _places_with(content) == {"input_blobs.text"}
    assert migrate() == {}
    job = db.scalar(text("SELECT payload FROM jobs WHERE job_id='job_legacy'"))
    job = json.loads(job)
    assert job["parse"]["params"] == {**{k: v for k, v in legacy_step["params"].items() if k != "content"},
                                      "content_ref": _ref(content)}
    assert yaml.safe_load(job["config_yaml"])["parse"]["params"]["content_ref"] == _ref(content)

    migrated = PipelineConfig.model_validate(read_json("runs/run_legacy.json")["config"])
    assert read_json("runs/run_legacy.json")["config_hash"] == migrated.config_hash()
    assert db.scalar(text("SELECT pipeline_config_hash FROM runs WHERE run_id='run_legacy'")) == migrated.config_hash()
    # 같은 설정으로 다시 빌드하면 새 설정 해시로도 기존 인덱스를 찾는다.
    new_part = json.loads(db.scalar(text(f"SELECT pipeline FROM index_versions WHERE index_version='{old_key}'")))
    new_key = f"idx_{stable_hash({'cfg': new_part, 'data': 'ds_x'}, 10)}"
    assert db.scalar(text(f"SELECT index_version FROM index_build_heads WHERE build_key='{new_key}'")) == old_key
    assert index_version_id(PipelineConfig.model_validate({**cfg, "parse": new_part["parse"]}), "ds_x") == new_key


def test_existing_manual_data_runs_in_experiments_before_and_after_migration(lab_env, test_cfg, monkeypatch):
    """manual 원문으로 만든 공유 인덱스를 '기존 데이터'로 고른 실험: 실행 직전 검사(고른 데이터의 인덱스 설정 ==
    실험 설정의 인덱스 부분)는 원문이 참조로 바뀐 행에서도, 원문이 그대로 남은 예전 행에서도 통과해야 한다."""
    from app import operators
    from app.api.main import app
    from app.config import PipelineConfig
    from app.experiments import plans
    from app.pipeline import offline
    from app.pipeline.offline import build_index
    from app.storage import db
    from app.workers.worker import main as work
    from tests.conftest import write_dataset

    monkeypatch.setattr(plans, "baseline_config", lambda: test_cfg)
    write_dataset(lab_env, [{"question_id": "q1", "question": "토너 교체 방법은?", "gold_pdf_pages": [2]}])
    content = _content()
    params = {**operators.normalize_params("parse", "manual", {"extract_images": False}), "content": content}
    built = build_index(PipelineConfig.model_validate({**test_cfg.model_dump(), "parse": {"op": "manual", "params": params}}))
    stored = json.loads(db.scalar(text(f"SELECT pipeline FROM index_versions WHERE index_version='{built.index_version}'")))
    assert stored["parse"]["params"]["content_ref"] == _ref(content)

    def unexpected(*args, **kwargs):
        raise AssertionError("기존 데이터로 실행하는 실험은 파싱·임베딩을 다시 하지 않아야 합니다.")

    monkeypatch.setattr(offline, "parse_pdf_cached", unexpected)
    monkeypatch.setattr(offline, "embed_index", unexpected)
    client = TestClient(app)
    legacy = {**stored, "parse": {"op": "manual", "params": params}}
    for pipeline in (stored, legacy):  # 참조로 저장된 행, 원문이 그대로 남은 예전 행
        with db.transaction():
            db.execute(text("UPDATE index_versions SET pipeline=:p WHERE index_version=:v"),
                       {"p": db.dumps(pipeline), "v": built.index_version})
        reply = client.post("/api/experiments/plan", json={"dataset": "smoke",
                                                         "data": {"index_version": built.index_version}})
        assert reply.status_code == 200, reply.text
        work(once=True)
        exp = client.get(f"/api/experiments/{reply.json()['experiments'][0]}").json()["experiment"]
        assert exp["status"] == "done", exp["error"]
        assert exp["index_version"] == built.index_version
        assert content not in exp["config_yaml"]
