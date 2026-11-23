"""선별 이관의 개인정보 보존·테스트 제외·충돌 롤백을 작은 구형 DB로 검증한다."""
import json
from pathlib import Path

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import JSON, Column, MetaData, Table, Text, create_engine, func, select
from sqlalchemy.orm import Session

from app.config import baseline_config
from app.storage.models import (
    AgentSubmission, ApiKey, Artifact, Base, IndexBuildHead, IndexVersionRecord,
    PersonalOpenAIKey, Run, RunnerAuth, StageTrace, WorkTrace,
)
from scripts.migrate_submission_history import apply_migration, plan_migration

STAMP = "2026-11-23T10:00:00+00:00"


@pytest.fixture
def history(tmp_path):
    source = tmp_path / "legacy"
    source.mkdir()
    key = Fernet.generate_key()
    cipher = Fernet(key)
    (source / ".work-job-key").write_bytes(key)
    (source / ".lab.sqlite3.grading-openai-key").write_bytes(cipher.encrypt(b"sk-grading-fixture"))
    engine = create_engine(f"sqlite+pysqlite:///{source / 'lab.sqlite3'}")
    metadata = MetaData()
    for model in (AgentSubmission, Run, IndexVersionRecord, IndexBuildHead, StageTrace,
                  WorkTrace, Artifact, ApiKey, PersonalOpenAIKey, RunnerAuth):
        Table(model.__tablename__, metadata, *[
            Column(col.name, Text() if isinstance(col.type, JSON) else col.type,
                   primary_key=col.primary_key, nullable=col.nullable)
            for col in model.__table__.c
        ])
    metadata.create_all(engine)

    def put(model, **values):
        record = {col.name: values.get(col.name) for col in model.__table__.c}
        for col in model.__table__.c:
            if isinstance(col.type, JSON) and record[col.name] is not None:
                record[col.name] = json.dumps(record[col.name])
        with engine.begin() as connection:
            connection.execute(metadata.tables[model.__tablename__].insert().values(**record))

    put(AgentSubmission, submission_id="submission", work_id="discarded-work", work_name="old work", revision=7,
        index_version="official", commit_sha="a" * 40, config_hash="config", config={}, endpoint="https://lab.test",
        activated_at=STAMP, activated_by="owner@example.test", finished_at=STAMP, finished_by="owner@example.test")
    put(IndexVersionRecord, index_version="official", created_at=STAMP, created_by="owner@example.test",
        dataset_version="dataset", pipeline=baseline_config().index_part(), chunk_count=1,
        embedding_dim=4, status="ready", trace_id=None)
    put(IndexBuildHead, build_key="build", index_version="official")
    put(Run, run_id="retained", trace_id="trace", question="Real request", created_at=STAMP,
        created_by="submission:submission", index_version="official", status="ok", result_path="runs/retained.json")
    put(Run, run_id="test-run", trace_id="test-trace", question="Smoke", created_at=STAMP,
        created_by="api-test", index_version="official", status="ok", result_path="runs/test.json")
    put(StageTrace, stage_id="stage", trace_id="trace", run_id="retained", stage_name="rag_pipeline",
        stage_type="online", seq=0, start_time=STAMP, end_time=STAMP, status="ok",
        output_reference={"artifact": "traces/trace/output.json"})
    put(StageTrace, stage_id="test-stage", trace_id="test-trace", run_id="test-run", stage_name="rag_pipeline",
        stage_type="online", seq=0, start_time=STAMP, end_time=STAMP, status="ok")

    def artifact(path, content, work_id=None):
        payload = json.dumps(content).encode() if not isinstance(content, bytes) else content
        put(Artifact, path=path, category=path.split("/")[0], format=Path(path).suffix[1:],
            byte_count=len(payload), updated_at=STAMP, payload=payload, work_id=work_id)

    artifact("runs/retained.json", {"run_id": "retained", "generation": {"provider": "openai"}})
    artifact("runs/test.json", {"run_id": "test-run", "generation": {"provider": "mock"}})
    artifact("traces/trace/output.json", {"answer": "Real answer"})
    for name in ("manifest.json", "chunks.jsonl", "repr.jsonl", "docs.jsonl", "vectors.npy", "vector_manifest.jsonl"):
        artifact(f"indexes/official/{name}", {} if name.endswith(".json") else b"fixture")
    put(PersonalOpenAIKey, subject="google-subject", credential=cipher.encrypt(b"google-subject\0sk-personal-fixture").decode())
    put(ApiKey, owner="owner@example.test", digest="original-digest", fingerprint="original", created_at=STAMP,
        expires_at="2027-01-01T00:00:00+00:00", window_count=0)
    put(RunnerAuth, id=1, token_digest="runner-digest", issued_at=STAMP)
    target = tmp_path / "current" / "lab.sqlite3"
    target.parent.mkdir()
    current = create_engine(f"sqlite+pysqlite:///{target}")
    Base.metadata.create_all(current)
    yield source, target, engine, current, put, artifact
    engine.dispose()
    current.dispose()


def test_plan_selects_only_official_requests_and_their_dependencies(history):
    source, _, _, _, _, _ = history
    plan = plan_migration(source, "submission", 1)
    assert [row["run_id"] for row in plan.rows[Run]] == ["retained"]
    assert [row["stage_id"] for row in plan.rows[StageTrace]] == ["stage"]
    assert "runs/test.json" not in {row["path"] for row in plan.rows[Artifact]}
    assert not any(model.__tablename__ in {"rag_work", "rag_work_outputs", "experiments", "jobs"} for model in plan.rows)


def test_merge_reencrypts_credentials_and_repeating_it_is_idempotent(history, tmp_path):
    source, target, _, current, _, _ = history
    plan = plan_migration(source, "submission", 1)
    first = apply_migration(plan, target, tmp_path / "backup-first")
    assert first["inserted"]["runs"] == 1
    cipher = Fernet((target.parent / ".work-job-key").read_bytes())
    with Session(current) as session:
        saved = session.get(PersonalOpenAIKey, "google-subject")
        assert cipher.decrypt(saved.credential.encode()) == b"google-subject\0sk-personal-fixture"
        assert saved.credential != plan.rows[PersonalOpenAIKey][0]["credential"]
        assert session.get(ApiKey, "owner@example.test").digest == "original-digest"
    assert cipher.decrypt(target.with_name(".lab.sqlite3.grading-openai-key").read_bytes()) == b"sk-grading-fixture"
    second = apply_migration(plan, target, tmp_path / "backup-second")
    assert all(value == 0 for value in second["inserted"].values())
    with Session(current) as session:
        assert session.scalar(select(func.count()).select_from(Run)) == 1
    assert (tmp_path / "backup-first/lab.sqlite3").is_file()


def test_current_user_credentials_take_precedence(history, tmp_path):
    source, target, _, current, _, _ = history
    key = Fernet.generate_key()
    cipher = Fernet(key)
    (target.parent / ".work-job-key").write_bytes(key)
    current_token = cipher.encrypt(b"google-subject\0sk-current-key").decode()
    with Session(current) as session, session.begin():
        session.add(PersonalOpenAIKey(subject="google-subject", credential=current_token))
        session.add(ApiKey(owner="owner@example.test", digest="new-digest", fingerprint="new", created_at=STAMP,
                           expires_at="2027-01-01T00:00:00+00:00"))
    apply_migration(plan_migration(source, "submission", 1), target, tmp_path / "backup")
    with Session(current) as session:
        assert session.get(PersonalOpenAIKey, "google-subject").credential == current_token
        assert session.get(ApiKey, "owner@example.test").digest == "new-digest"


def test_wrong_source_encryption_key_does_not_import_data(history, tmp_path):
    source, target, _, current, _, _ = history
    (source / ".work-job-key").write_bytes(Fernet.generate_key())
    with pytest.raises(ValueError, match="cannot be decrypted"):
        apply_migration(plan_migration(source, "submission", 1), target, tmp_path / "backup")
    with Session(current) as session:
        assert session.scalar(select(func.count()).select_from(Run)) == 0


def test_missing_current_cipher_key_never_replaces_an_existing_grading_key(history, tmp_path):
    source, target, _, current, _, _ = history
    protected = target.with_name(".lab.sqlite3.grading-openai-key")
    protected.write_bytes(b"existing-encrypted-grading-key")
    with pytest.raises(ValueError, match="without their encryption key"):
        apply_migration(plan_migration(source, "submission", 1), target, tmp_path / "backup")
    assert protected.read_bytes() == b"existing-encrypted-grading-key"
    assert not (target.parent / ".work-job-key").exists()
    with Session(current) as session:
        assert session.scalar(select(func.count()).select_from(Run)) == 0


def test_refuses_wrong_request_count_and_missing_artifacts(history):
    source, _, engine, _, _, _ = history
    with pytest.raises(ValueError, match="Expected 31"):
        plan_migration(source, "submission", 31)
    with engine.begin() as connection:
        table = Table("artifacts", MetaData(), autoload_with=engine)
        connection.execute(table.delete().where(table.c.path == "traces/trace/output.json"))
    with pytest.raises(ValueError, match="Missing referenced artifact"):
        plan_migration(source, "submission", 1)


def test_private_assets_cannot_be_published_as_shared_history(history):
    source, _, engine, _, _, _ = history
    # A private asset with the same reference is detected before any target write.
    from sqlalchemy import update
    table = Table("artifacts", MetaData(), autoload_with=engine)
    with engine.begin() as connection:
        connection.execute(update(table).where(table.c.path == "traces/trace/output.json").values(work_id="private-work"))
    with pytest.raises(ValueError, match="Invalid shared artifact"):
        plan_migration(source, "submission", 1)


def test_removal_refuses_real_requests_and_rolls_back(history, tmp_path):
    source, target, _, current, _, _ = history
    with Session(current) as session, session.begin():
        session.add(Run(run_id="real", trace_id="current-trace", created_at=STAMP, created_by="cli", status="ok",
                        result_path="runs/real.json"))
        body = json.dumps({"generation": {"provider": "openai"}}).encode()
        session.add(Artifact(path="runs/real.json", category="runs", format="json", byte_count=len(body),
                             updated_at=STAMP, payload=body))
    with pytest.raises(ValueError, match="not a deployment smoke test"):
        apply_migration(plan_migration(source, "submission", 1), target, tmp_path / "backup", remove_runs=("real",))
    with Session(current) as session:
        assert session.get(Run, "real") is not None
        assert session.get(Run, "retained") is None


def test_smoke_cleanup_and_import_roll_back_together_on_conflict(history, tmp_path):
    source, target, _, current, _, _ = history
    with Session(current) as session, session.begin():
        session.add(Run(run_id="smoke", trace_id="smoke-trace", created_at=STAMP, created_by="cli", status="ok",
                        result_path="runs/smoke.json"))
        session.add(Run(run_id="retained", trace_id="different", created_at=STAMP, status="ok"))
        body = json.dumps({"generation": {"provider": "mock"}}).encode()
        session.add(Artifact(path="runs/smoke.json", category="runs", format="json", byte_count=len(body),
                             updated_at=STAMP, payload=body))
    with pytest.raises(ValueError, match="Conflicting historical record"):
        apply_migration(plan_migration(source, "submission", 1), target, tmp_path / "backup", remove_runs=("smoke",))
    with Session(current) as session:
        assert session.get(Run, "smoke") is not None
        assert session.get(Artifact, "runs/smoke.json") is not None
