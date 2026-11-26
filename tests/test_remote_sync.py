"""All sync tests use temporary databases, source PDFs and vector collections."""
from __future__ import annotations

import asyncio
import hashlib
import io
import shutil
import sqlite3
import stat
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pytest
from sqlalchemy import func, select, update

from app.config import get_settings
from app.errors import Conflict
from app.remote_sync import bundle, client, rescore, service
from app.remote_sync.schema import Manifest, canonical, content_hash, digest
from app.storage import api_keys, db
from app.storage.models import (Artifact, Experiment, ImportItem, IndexVersionRecord, Job, LabRun,
                               RemoteImport, Run)
from app.workers import queue
from app.workers.worker import run_next
from conftest import write_dataset


def api(method, path, **kwargs):
    from app.api.main import create_app
    async def call():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(serve_web=False)), base_url="http://test") as session:
            return await session.request(method, path, **kwargs)
    return asyncio.run(call())


@pytest.fixture()
def exported(lab_env, test_cfg, tmp_path):
    from app.experiments.runner import create_experiment, run_experiment
    from app.pipeline.offline import build_index
    write_dataset(lab_env, [{"question_id": "jam", "question": "용지 걸림 해결", "gold_pdf_pages": [2]}])
    version = build_index(test_cfg, created_by="local").index_version
    eid = create_experiment("local test", "local", test_cfg, "smoke", hypothesis="test hypothesis")
    from app.experiments import notes
    with db.transaction() as session:
        notes.record_before_run(session, eid, "local", expected_result="local note", falsification_criteria="fails")
    run_experiment(eid)
    path = tmp_path / "bundle.zip"
    manifest = bundle.export_bundle([f"embedding:{version}", f"experiment:{eid}"], "local", path, "test-laptop")
    return path, manifest, version, eid


def target_env(lab_env, set_env, name="target"):
    path = lab_env / name
    set_env(RAG_DB_PATH=str(path / "lab.sqlite3"), RAG_ARTIFACT_DIR=str(path / "artifacts"))
    from app.pipeline.index_store import clear_caches
    clear_caches()
    return path


def import_path(path, owner="alice"):
    staged = path.with_name(service.new_id("upload") + ".zip")
    shutil.copyfile(path, staged)
    result = service.queue_import(staged, owner)
    assert run_next()
    job = queue.get(result["job_id"])
    assert job["status"] == "done", job
    return service.get_import(result["import_id"], owner)


def test_roundtrip_search_metrics_notes_and_provenance(exported, lab_env, set_env):
    from app.core.embedding.embedders import HashEmbedder
    from app.pipeline.index_store import ensure_vector_index, load_index
    from app.storage import vector_store
    path, manifest, version, eid = exported
    query = HashEmbedder(64).embed_query("용지 걸림 해결")
    a, _ = vector_store.search(version, query, 5, exact=True)
    vectors = load_index(version).vectors().copy()
    summary = db.scalar(select(Experiment.summary).where(Experiment.experiment_id == eid))
    target_env(lab_env, set_env)
    record = import_path(path)
    mapping = {i["original_id"]: i["target_id"] for i in record["items"]}
    imported = mapping[version]
    b, _ = vector_store.search(imported, query, 5, exact=True)
    assert [h["chunk_id"] for h in b] == [h["chunk_id"] for h in a]
    assert np.allclose([h["score"] for h in b], [h["score"] for h in a])
    assert np.array_equal(load_index(imported).vectors(), vectors)
    assert db.scalar(select(Experiment.summary).where(Experiment.experiment_id == mapping[eid])) == summary
    assert db.scalar(select(Experiment.hypothesis).where(Experiment.experiment_id == mapping[eid])) == "test hypothesis"
    assert not ensure_vector_index(imported)
    assert service.provenance("experiment", mapping[eid], "alice")["score_origin"] == "local"
    assert all(row["created_by"] == "alice" for row in db.rows(select(Run.created_by)))


def test_idempotency_and_different_selection_order(exported, lab_env, set_env, tmp_path):
    path, manifest, version, eid = exported
    other = tmp_path / "second.zip"
    second = bundle.export_bundle([f"experiment:{eid}"], "local", other, "test-laptop")
    assert {i.key: i.content_hash for i in second.items} == {i.key: i.content_hash for i in manifest.items}
    target_env(lab_env, set_env)
    first = import_path(path)
    count = db.scalar(select(func.count()).select_from(IndexVersionRecord))
    check = service.preflight(manifest, "alice")
    assert check["ok"] and not check["create"]
    again = import_path(other)
    assert db.scalar(select(func.count()).select_from(IndexVersionRecord)) == count
    assert all(not i["created"] for i in again["items"])
    assert {i["target_id"] for i in first["items"]} == {i["target_id"] for i in again["items"]}
    with pytest.raises(Conflict, match="다른 가져오기"):
        service.delete_import(first["import_id"], "alice")
    service.delete_import(again["import_id"], "alice")
    service.delete_import(first["import_id"], "alice")
    assert db.scalar(select(func.count()).select_from(IndexVersionRecord)) == 0


def test_id_collision_never_overwrites(exported, lab_env, set_env):
    path, manifest, version, eid = exported
    original = db.row(select(IndexVersionRecord).where(IndexVersionRecord.index_version == version))
    target_env(lab_env, set_env)
    original["dataset_version"] = "different"
    db.add(IndexVersionRecord(**original))
    imported = import_path(path)
    mapped = next(i["target_id"] for i in imported["items"] if i["original_id"] == version)
    assert mapped != version
    assert db.scalar(select(IndexVersionRecord.dataset_version).where(IndexVersionRecord.index_version == version)) == "different"
    assert db.scalar(select(Experiment.index_version).where(Experiment.experiment_id == eid)) == mapped


def test_preflight_missing_pdf_version_model_dimension(exported, lab_env, set_env):
    path, original, version, eid = exported
    target_env(lab_env, set_env)
    pdf = get_settings().pdf_dir / "sample_manual.pdf"
    pdf.unlink()
    check = service.preflight(original, "alice")
    assert not check["ok"] and "sample_manual.pdf(같은 내용)가 없어요" in " ".join(check["problems"])
    manifest = original.model_copy(deep=True)
    manifest.format_version = 999
    assert "형식 버전" in " ".join(service.preflight(manifest, "alice")["problems"])
    manifest = original.model_copy(deep=True)
    item = next(i for i in manifest.items if i.kind == "index")
    item.embeddings[0].dimension = 1024
    item.embeddings[0].model = "wrong"
    item.content_hash = content_hash(item)
    problems = " ".join(service.preflight(manifest, "alice")["problems"])
    assert "모델" in problems and "차원" in problems


def test_same_pdf_hash_different_filename(exported, lab_env, set_env):
    path, manifest, version, eid = exported
    target_env(lab_env, set_env)
    (get_settings().pdf_dir / "sample_manual.pdf").rename(get_settings().pdf_dir / "renamed.pdf")
    assert service.preflight(manifest, "alice")["ok"]
    imported = import_path(path)
    mapped = next(i["target_id"] for i in imported["items"] if i["original_id"] == version)
    raw = db.scalar(select(Artifact.payload).where(Artifact.path == f"indexes/{mapped}/chunks.jsonl"))
    assert b"renamed.pdf" in raw and b"sample_manual.pdf" not in raw


def repack(path, out, mutate):
    with zipfile.ZipFile(path) as source:
        files = {i.filename: source.read(i) for i in source.infolist()}
    mutate(files)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for key, value in files.items():
            target.writestr(key, value)
    return out


@pytest.mark.parametrize("name", ["../escape.json", "/abs.json", "files/db.sqlite3", "files/test.py", "files/00000.exe"])
def test_reject_unsafe_files(exported, tmp_path, name):
    path, *_ = exported
    unsafe = repack(path, tmp_path / "unsafe.zip", lambda files: files.update({name: b"{}"}))
    with pytest.raises(ValueError, match="허용하지 않는 ZIP"):
        bundle.read_bundle(unsafe)


def test_reject_symlink_bomb_hash_and_forged_npy(exported, tmp_path, set_env):
    path, *_ = exported
    link = tmp_path / "symlink.zip"
    with zipfile.ZipFile(link, "w") as z:
        info = zipfile.ZipInfo("files/00000.json")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, "/etc/passwd")
    with pytest.raises(ValueError, match="링크"):
        bundle.read_bundle(link)
    bomb = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("files/00000.json", b"x" * (3 * 1024 * 1024))
    with pytest.raises(ValueError, match="과대 압축"):
        bundle.read_bundle(bomb)
    corrupted = repack(path, tmp_path / "corrupt.zip", lambda files: files.update({next(k for k in files if k.startswith("files/")): b"{}"}))
    with pytest.raises(ValueError, match="크기|SHA"):
        bundle.read_bundle(corrupted)
    buf = io.BytesIO()
    np.lib.format.write_array_header_1_0(buf, {"shape": (2**50, 64), "fortran_order": False, "descr": "<f4"})
    with pytest.raises(ValueError, match="크기"):
        bundle.validate_array(buf.getvalue())
    set_env(RAG_IMPORT_MAX_MB="1")
    too_large = tmp_path / "large.zip"
    too_large.write_bytes(b"x" * (1024 * 1024 + 1))
    with pytest.raises(ValueError, match="상한"):
        bundle.read_bundle(too_large)


def test_api_auth_streaming_owner_and_feature_switch(exported, lab_env, set_env):
    path, manifest, *_ = exported
    target_env(lab_env, set_env)
    assert api("POST", "/api/imports/check", json=manifest.model_dump()).status_code == 401
    key = api_keys.issue("real-owner")["key"]
    headers = {"Authorization": "Bearer " + key}
    assert api("POST", "/api/imports/check", headers=headers, json=manifest.model_dump()).status_code == 200
    # This exception must not grant API keys general write access.
    assert api("POST", "/api/config/presets", headers=headers, json={}).status_code == 403
    reply = api("POST", "/api/imports", headers={**headers, "Content-Type": "application/zip"}, content=path.read_bytes())
    assert reply.status_code == 202, reply.text
    assert run_next()
    rid = reply.json()["import_id"]
    record = service.get_import(rid, "real-owner")
    assert record["owner"] == "real-owner" and record["status"] == "done"
    assert api("GET", f"/api/imports/{rid}", headers=headers).json()["job"]["status"] == "done"
    other_key = api_keys.issue("other")["key"]
    assert api("DELETE", f"/api/imports/{rid}", headers={"Authorization": "Bearer " + other_key}).status_code == 404
    from app.storage.models import ApiKey
    db.execute(update(ApiKey).where(ApiKey.owner == "real-owner").values(expires_at="2000-01-01T00:00:00+00:00"))
    assert api("GET", "/api/imports", headers=headers).status_code == 401
    set_env(RAG_IMPORTS_ENABLED="0")
    assert api("GET", "/api/imports", headers=headers).status_code == 404


def test_remote_rescore_preserves_local_scores(exported, lab_env, set_env):
    path, manifest, version, eid = exported
    target_env(lab_env, set_env)
    imported = import_path(path)
    source = db.row(select(Experiment).where(Experiment.experiment_id == eid))
    result = rescore.enqueue(eid, "alice")
    assert run_next()
    job = queue.get(result["job_id"])
    assert job["status"] == "done", job
    remote = db.row(select(Experiment).where(Experiment.experiment_id == result["experiment_id"]))
    assert remote["summary"]["n_questions"] == source["summary"]["n_questions"]
    assert db.scalar(select(Experiment.summary).where(Experiment.experiment_id == eid)) == source["summary"]
    with pytest.raises(Conflict, match="다른 결과"):
        service.delete_import(imported["import_id"], "alice")


def test_existing_database_gets_new_tables_without_column_migration(lab_env, tmp_path, set_env):
    old = tmp_path / "old.sqlite3"
    # SQLAlchemy's established create_all path adds only missing tables on the next connection.
    with sqlite3.connect(old) as conn:
        conn.execute("CREATE TABLE marker (value TEXT)")
        conn.execute("INSERT INTO marker VALUES ('preserved')")
    from sqlalchemy import create_engine
    from app.storage.models import Base
    legacy = create_engine("sqlite:///" + str(old))
    new_tables = {"imports", "import_items", "remote_labs", "remote_pushes"}
    Base.metadata.create_all(legacy, tables=[table for name, table in Base.metadata.tables.items() if name not in new_tables])
    legacy.dispose()
    with sqlite3.connect(old) as conn:
        assert not new_tables & {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    set_env(RAG_DB_PATH=str(old))
    from app.api.main import create_app
    create_app(serve_web=False)
    db.get_engine()
    with sqlite3.connect(old) as conn:
        assert conn.execute("SELECT value FROM marker").fetchone() == ("preserved",)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"imports", "import_items", "remote_labs", "remote_pushes"} <= names


def test_remote_key_encrypted_and_scoped(lab_env):
    from app.storage.models import RemoteLab
    key = "rlab_this-is-a-secret"
    result = client.save("alice", "https://lab.example.test", "laptop", key)
    assert key not in str(result) and key not in str(client.settings("alice"))
    row = db.row(select(RemoteLab).where(RemoteLab.owner == "alice"))
    assert key not in row["credential"]
    assert not client.settings("bob")["configured"]
    with pytest.raises(ValueError):
        client.validate_url("https://alice:password@lab.test")


def test_direct_auth_rejects_missing_expired_and_preserves_owner(lab_env):
    from fastapi import FastAPI, HTTPException
    from starlette.requests import Request
    from app.api.routes.imports import import_owner
    def request(token=None):
        return Request({"type": "http", "app": FastAPI(), "method": "POST", "path": "/api/imports", "headers":
                        [(b"authorization", ("Bearer " + token).encode())] if token else []})
    with pytest.raises(HTTPException) as missing:
        import_owner(request())
    assert missing.value.status_code == 401
    issued = api_keys.issue("owner-from-key")["key"]
    assert import_owner(request(issued)) == "owner-from-key"
    from app.storage.models import ApiKey
    db.execute(update(ApiKey).values(expires_at="2000-01-01T00:00:00+00:00"))
    with pytest.raises(HTTPException) as expired:
        import_owner(request(issued))
    assert expired.value.status_code == 401


def test_saved_version_lineage_roundtrip_and_catalog(lab_env, test_cfg, set_env, tmp_path):
    from app.experiments import data_versions, embedding_catalog, pdf_catalog
    from app.experiments.data_versions import ParseVersion, ChunkVersion, EmbedVersion
    parse = data_versions.create_parse(ParseVersion(filename="sample_manual.pdf", parse=test_cfg.parse), "local")
    chunk = data_versions.create_chunk(ChunkVersion(source=parse, chunking=test_cfg.chunking), "local")
    embedding = data_versions.create_embedding(EmbedVersion(source=chunk, embed=test_cfg.indexes[0].embedder), "local", None)
    path = tmp_path / "versions.zip"
    manifest = bundle.export_bundle([f"embedding:{embedding['record_id']}"], "local", path)
    assert {i.kind for i in manifest.items} == {"parsing", "chunking", "embedding"}
    target_env(lab_env, set_env)
    result = import_path(path)
    assert len(result["items"]) == 3
    assert len(pdf_catalog.catalog_records("alice")) == 1
    assert len(embedding_catalog.catalog_records("alice")) == 1
    assert not embedding_catalog.catalog_records("bob")
    record = db.row(select(LabRun).where(LabRun.record_id == embedding["record_id"]))
    matrix, chunks = data_versions._version_vectors(record, "alice")
    assert matrix.shape == (len(chunks), 64)
    # Private versions cannot be reused across different API-key owners.
    bob = import_path(path, "bob")
    assert all(i["created"] for i in bob["items"])
    assert len(embedding_catalog.catalog_records("bob")) == 1


def test_work_metadata_outputs_and_vectors_roundtrip(lab_env, test_cfg, set_env, tmp_path):
    from app.experiments.workbench import records, jobs
    from app.pipeline import index_store
    work = records.create(records.WorkRequest(source_file="sample_manual.pdf", question="용지 걸림"), "local")
    work_id = work["work_id"]
    for stage in ("parse", "chunking", "embed"):
        current = records.get_record(work_id, "local")
        config = {"parse": test_cfg.parse.model_dump(), "chunking": test_cfg.chunking.model_dump(),
                  "embed": test_cfg.indexes[0].embedder.model_dump()}[stage]
        from app.experiments.workbench.steps import StepRequest
        jobs.start_job(work_id, "local", stage, StepRequest(revision=current["revision"], config=config))
        assert run_next("steps")
    path = tmp_path / "work.zip"
    manifest = bundle.export_bundle([f"work:{work_id}"], "local", path)
    assert {"work", "output", "index", "trace"} <= {i.kind for i in manifest.items}
    target_env(lab_env, set_env)
    imported = import_path(path)
    moved = records.get_work(work_id, "alice")
    assert {"parse", "chunking", "embed"} <= set(moved["completed"])
    assert imported["status"] == "done"
    with pytest.raises(Exception):
        records.get_work(work_id, "bob")


def test_vector_change_changes_parent_hash_and_keeps_old_index(exported, lab_env, set_env, tmp_path):
    from app.remote_sync.schema import content_hashes, json_loads
    from app.pipeline.index_store import load_index
    path, manifest, version, eid = exported
    changed = tmp_path / "changed.zip"
    original_vectors = load_index(version).vectors().copy()
    def alter(files):
        meta = Manifest.model_validate(json_loads(files["manifest.json"]))
        vectors = next(i for i in meta.items if i.original_id == f"indexes/{version}/vectors.npy")
        buffer = io.BytesIO()
        np.save(buffer, -original_vectors, allow_pickle=False)
        raw = buffer.getvalue()
        files[vectors.files[0].path] = raw
        vectors.files[0].sha256 = hashlib.sha256(raw).hexdigest()
        vectors.files[0].size = len(raw)
        hashes = content_hashes(meta.items)
        for item in meta.items:
            item.content_hash = hashes[item.key]
        files["manifest.json"] = canonical(meta.model_dump())
    repack(path, changed, alter)
    altered, _ = bundle.read_bundle(changed)
    before = next(i for i in manifest.items if i.kind == "index")
    after = next(i for i in altered.items if i.kind == "index")
    assert before.content_hash != after.content_hash
    target_env(lab_env, set_env)
    first = import_path(path)
    second = import_path(changed)
    old_id = next(i["target_id"] for i in first["items"] if i["kind"] == "index")
    new_id = next(i["target_id"] for i in second["items"] if i["kind"] == "index")
    assert old_id != new_id
    assert np.array_equal(load_index(old_id).vectors(), original_vectors)
    assert np.array_equal(load_index(new_id).vectors(), -original_vectors)


def streamed_request(chunks, headers):
    from fastapi import FastAPI
    from starlette.requests import Request
    iterator = iter(chunks)
    async def receive():
        try:
            return {"type": "http.request", "body": next(iterator), "more_body": True}
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}
    return Request({"type": "http", "app": FastAPI(), "method": "POST", "path": "/api/imports",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}, receive)


def test_stream_upload_and_actual_size_limit_direct(exported, lab_env, set_env, monkeypatch):
    from fastapi import HTTPException
    from app.api.routes import imports
    path, manifest, *_ = exported
    target_env(lab_env, set_env)
    async def inline(fn, *args):
        return fn(*args)
    monkeypatch.setattr(imports, "run_in_threadpool", inline)
    token = api_keys.issue("actual-owner")["key"]
    raw = path.read_bytes()
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/zip"}
    request = streamed_request([raw[:100], raw[100:]], headers)
    owner = imports.import_owner(request)
    uploaded = asyncio.run(imports.upload(request, owner))
    assert run_next()
    assert service.get_import(uploaded["import_id"], "actual-owner")["status"] == "done"
    set_env(RAG_IMPORT_MAX_MB="1")
    request = streamed_request([b"x" * 600000, b"x" * 600000], headers)
    with pytest.raises(HTTPException) as too_big:
        asyncio.run(imports.upload(request, "actual-owner"))
    assert too_big.value.status_code == 413
    assert not list(service.staging_dir().glob("*.zip"))


def test_restore_failure_is_atomic_and_reports_job_error(exported, lab_env, set_env, monkeypatch):
    from app.pipeline import index_store
    path, manifest, *_ = exported
    target_env(lab_env, set_env)
    def fail(*args):
        raise RuntimeError("검색 색인을 복원하지 못했어요.")
    monkeypatch.setattr(index_store, "ensure_vector_index", fail)
    upload = path.with_name("failure.zip")
    shutil.copyfile(path, upload)
    result = service.queue_import(upload, "alice")
    assert run_next()
    assert queue.get(result["job_id"])["status"] == "failed"
    assert service.get_import(result["import_id"], "alice")["status"] == "failed"
    assert db.scalar(select(func.count()).select_from(IndexVersionRecord)) == 0
    assert db.scalar(select(func.count()).select_from(Experiment)) == 0
    assert db.scalar(select(func.count()).select_from(Artifact)) == 0
    assert not list(service.staging_dir().glob("*.zip"))


def test_reject_unknown_row_fields_and_unsupported_format(exported, tmp_path):
    from app.remote_sync.schema import content_hashes, json_loads
    path, manifest, *_ = exported
    def invalid_version(files):
        meta = json_loads(files["manifest.json"])
        meta["format_version"] = 999
        files["manifest.json"] = canonical(meta)
    repack(path, tmp_path / "version.zip", invalid_version)
    with pytest.raises(ValueError, match="형식 버전"):
        bundle.read_bundle(tmp_path / "version.zip")
    def invalid_row(files):
        meta = Manifest.model_validate(json_loads(files["manifest.json"]))
        experiment = next(i for i in meta.items if i.kind == "experiment")
        file = experiment.files[0]
        row = json_loads(files[file.path])
        row["record"]["credential"] = "not-an-allowed-field"
        raw = canonical(row)
        files[file.path] = raw
        file.sha256 = hashlib.sha256(raw).hexdigest()
        file.size = len(raw)
        hashes = content_hashes(meta.items)
        for item in meta.items:
            item.content_hash = hashes[item.key]
        files["manifest.json"] = canonical(meta.model_dump())
    repack(path, tmp_path / "row.zip", invalid_row)
    with pytest.raises(ValueError, match="Extra inputs"):
        bundle.read_bundle(tmp_path / "row.zip")


def test_default_hash_model_and_key_validation_never_echo_secret(lab_env, test_cfg, tmp_path):
    from app.api.routes import remote_sync
    from fastapi import HTTPException
    from app.experiments import data_versions
    from app.experiments.data_versions import ParseVersion, ChunkVersion, EmbedVersion
    parse = data_versions.create_parse(ParseVersion(filename="sample_manual.pdf", parse=test_cfg.parse), "local")
    chunk = data_versions.create_chunk(ChunkVersion(source=parse, chunking=test_cfg.chunking), "local")
    embedding = data_versions.create_embedding(EmbedVersion(source=chunk, embed={"op": "hash"}), "local", None)
    path = tmp_path / "default.zip"
    manifest = bundle.export_bundle([f"embedding:{embedding['record_id']}"], "local", path)
    item = next(i for i in manifest.items if i.kind == "embedding")
    assert item.embeddings[0].model == "hash-256"
    assert service.preflight(manifest, "local")["ok"]
    bundle.read_bundle(path)
    secret = "rlab_" + "s" * 600
    request = streamed_request([canonical({"url": "https://example.com", "device": "local", "key": secret})], {})
    with pytest.raises(HTTPException) as invalid:
        asyncio.run(remote_sync.save(request, "local"))
    assert invalid.value.status_code == 422 and secret not in str(invalid.value)


def test_outgoing_http_zip_auth_redirects_and_key_redaction(exported, monkeypatch):
    from app.remote_sync.client import RemoteClient, RemoteError
    path, manifest, *_ = exported
    key, seen = "rlab_transport-secret", []
    original_client = httpx.Client
    def handler(request):
        seen.append(str(request.url))
        assert request.headers["Authorization"] == "Bearer " + key
        if request.url.path == "/api/imports/check":
            assert __import__('json').loads(request.content)["format_version"] == 1
            return httpx.Response(200, json={"ok": True, "message": key, key: "also-redact-keys"})
        assert request.url.path == "/api/imports"
        assert request.headers["Content-Type"] == "application/zip"
        assert request.read() == path.read_bytes()
        return httpx.Response(307, headers={"Location": "https://different.example.test"})
    def factory(**kwargs):
        assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        return original_client(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(httpx, "Client", factory)
    remote = RemoteClient("https://remote.example.test", key)
    response = remote.check(manifest)
    assert key not in str(response) and response["message"] == "***"
    with pytest.raises(RemoteError):
        remote.upload(path)
    assert len(seen) == 2 and all("remote.example.test" in url for url in seen)
