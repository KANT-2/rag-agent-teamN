"""ORM 제약·동시 초기화·트랜잭션 롤백 검증."""
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, event, func, select, update
from sqlalchemy.exc import IntegrityError
from app.storage import db
from app.storage.models import Base, IndexVersionRecord, InputBlob, Job


def _job(**values):
    return Job(job_id="j", kind="build_index", owner="a", payload={}, progress={}, created_at="t", updated_at="t", **values)


def test_status_columns_reject_unknown_values(lab_env):
    with pytest.raises(IntegrityError):
        db.add(_job(status="retired"))
    with pytest.raises(IntegrityError):
        db.add(IndexVersionRecord(index_version="iv", created_at="t", dataset_version="ds", pipeline={}, status="retired"))


def test_finished_jobs_cannot_keep_a_credential(lab_env):
    db.add(_job(status="queued", credential="sealed"))
    with pytest.raises(IntegrityError):
        db.execute(update(Job).where(Job.job_id == "j").values(status="done"))
    assert db.scalar(select(Job.status).where(Job.job_id == "j")) == "queued"
    db.execute(update(Job).where(Job.job_id == "j").values(status="done", credential=None))


def test_schema_is_created_once_per_database_file(lab_env):
    calls = []
    def created(metadata, connection, **kwargs):
        calls.append(connection.engine)
    event.listen(Base.metadata, "after_create", created)
    path = lab_env / "fresh.sqlite3"
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            engines = list(executor.map(lambda _: db.get_engine(path), range(4)))
        assert len(calls) == 1 and all(engine is engines[0] for engine in engines)
    finally:
        event.remove(Base.metadata, "after_create", created)


def test_legacy_cached_records_survive_git_storage_upgrade(lab_env):
    from app.storage.migrations import migrate
    from app.storage.models import ExperimentRecord, ExperimentRecordFile

    path = lab_env / 'legacy-records.sqlite3'
    legacy = create_engine(f'sqlite:///{path}')
    Base.metadata.create_all(legacy)
    with legacy.begin() as connection:
        connection.execute(ExperimentRecord.__table__.insert().values(
            record_id='rec_old', owner='team', title='existing record', kind='attachment',
            agent_tool='legacy', created_at='t', uploaded_at='t', metrics={}, manifest={}))
        connection.execute(ExperimentRecordFile.__table__.insert().values(
            record_id='rec_old', path='notes.md', sha256='cached', bytes=42))
        for table, columns in {'records': ('source', 'git_commit', 'manifest_blob', 'branches'),
                               'record_files': ('git_blob', 'lfs')}.items():
            for column in columns:
                connection.exec_driver_sql(f'ALTER TABLE {table} DROP COLUMN {column}')
    legacy.dispose()

    engine = db.get_engine(path)
    migrate(engine)  # A later restart must also succeed without changing existing rows.
    with engine.connect() as connection:
        record = connection.execute(select(ExperimentRecord)).mappings().one()
        file = connection.execute(select(ExperimentRecordFile)).mappings().one()
    assert record['title'] == 'existing record' and record['source'] == 'server'
    assert record['git_commit'] is None and record['manifest_blob'] is None and record['branches'] is None
    assert file['sha256'] == 'cached' and file['bytes'] == 42 and file['git_blob'] is None and file['lfs'] == 0


def test_nested_writes_rollback_together(lab_env):
    with pytest.raises(RuntimeError, match="rollback"):
        with db.transaction():
            db.add(_job(status="queued"))
            with db.transaction():
                db.add(InputBlob(sha256="blob", text="t", chars=1, created_at="t"))
            raise RuntimeError("rollback")
    assert db.scalar(select(func.count()).select_from(Job)) == 0
    assert db.scalar(select(func.count()).select_from(InputBlob)) == 0


def test_multiple_processes_can_initialize_the_same_database(lab_env):
    path = lab_env / "multiprocess.sqlite3"
    script = (
        "from pathlib import Path; import sys; from sqlalchemy import inspect; "
        "from app.storage import db; from app.storage.models import Base; "
        "engine=db.get_engine(Path(sys.argv[1])); "
        "assert set(inspect(engine).get_table_names()) == set(Base.metadata.tables)"
    )
    def initialize(_):
        return subprocess.run([sys.executable, "-c", script, str(path)],
                              env={**os.environ, "RAG_SKIP_DOTENV": "1"},
                              capture_output=True, text=True, timeout=30)
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(initialize, range(4)))
    assert all(result.returncode == 0 for result in results), [result.stderr for result in results]
