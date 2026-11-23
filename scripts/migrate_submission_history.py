"""선택한 공식 제출의 실요청과 사용자 인증 정보만 현재 ORM 저장소에 병합한다.

기본 실행은 계획 조회다. --apply는 운영 프로세스를 중지한 뒤 사용한다.
실험 예제·개인 작업·작업 큐·캐시·MCP 고정 결과는 가져오지 않는다.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import shutil
import sqlite3

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import JSON, MetaData, Table, create_engine, delete, inspect, or_, select
from sqlalchemy.orm import Session

from app.storage.credentials import valid_api_key
from app.storage import db
from app.storage.models import (
    AgentSubmission, ApiKey, Artifact, Base, IndexBuildHead, IndexVersionRecord,
    Job, PersonalOpenAIKey, Run, RunnerAuth, StageTrace, WorkTrace,
)

ARTIFACT_CATEGORIES = {"indexes", "parsed", "runs", "traces", "experiments"}
PRESERVE_CURRENT = {ApiKey, PersonalOpenAIKey, RunnerAuth, IndexBuildHead}


@dataclass
class MigrationPlan:
    source: Path
    submission_id: str
    rows: dict[type[Base], list[dict]] = field(repr=False)

    def summary(self) -> dict:
        return {"submission_id": self.submission_id,
                "selected": {model.__tablename__: len(rows) for model, rows in self.rows.items()},
                "excluded": ["example experiments", "ad hoc/test requests", "personal works and outputs",
                             "version jobs and previews", "MCP pins", "cache and model catalogs"]}


def artifact_references(value) -> set[str]:
    found = set()
    if isinstance(value, str):
        path = Path(value)
        if len(path.parts) > 1 and path.parts[0] in ARTIFACT_CATEGORIES and path.suffix in {".json", ".jsonl", ".npy"}:
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Unsafe legacy artifact reference")
            found.add(value)
    elif isinstance(value, dict):
        for item in value.values():
            found.update(artifact_references(item))
    elif isinstance(value, list):
        for item in value:
            found.update(artifact_references(item))
    return found


def plan_migration(source: Path, submission_id: str, expected_runs: int) -> MigrationPlan:
    source = source.resolve()
    database = source / "lab.sqlite3"
    if not database.is_file():
        raise ValueError("Source backup database does not exist")
    engine = create_engine(f"sqlite+pysqlite:///{database.as_uri()}?mode=ro&uri=true")
    metadata = MetaData()
    rows = {}
    try:
        with engine.connect() as connection:
            def read(model, **filters):
                table = metadata.tables.get(model.__tablename__)
                if table is None:
                    table = Table(model.__tablename__, metadata, autoload_with=engine)
                query = select(table).filter_by(**filters)
                result = []
                for record in connection.execute(query).mappings():
                    values = {col.name: record[col.name] for col in model.__table__.c}
                    for col in model.__table__.c:
                        if isinstance(col.type, JSON) and isinstance(values[col.name], str):
                            values[col.name] = json.loads(values[col.name])
                    result.append(values)
                return result

            submissions = read(AgentSubmission, submission_id=submission_id)
            if len(submissions) != 1 or submissions[0]["finished_at"] is None:
                raise ValueError("Select one finished official submission")
            runs = read(Run, created_by=f"submission:{submission_id}")
            if len(runs) != expected_runs or any(r["status"] != "ok" or r["experiment_id"] for r in runs):
                raise ValueError(f"Expected {expected_runs} successful official requests; found {len(runs)}")
            rows[AgentSubmission] = submissions
            rows[Run] = runs
            index_ids = {run["index_version"] for run in runs}
            if index_ids != {submissions[0]["index_version"]}:
                raise ValueError("Submission and request indexes disagree")
            indexes = [row for index_id in index_ids for row in read(IndexVersionRecord, index_version=index_id)]
            if len(indexes) != len(index_ids) or any(row["status"] != "ready" or row["work_id"] for row in indexes):
                raise ValueError("Official requests require a ready shared index")
            rows[IndexVersionRecord] = indexes
            rows[IndexBuildHead] = [row for row in read(IndexBuildHead) if row["index_version"] in index_ids]
            trace_ids = {run["trace_id"] for run in runs} | {row["trace_id"] for row in indexes if row["trace_id"]}
            rows[StageTrace] = [row for trace_id in sorted(trace_ids) for row in read(StageTrace, trace_id=trace_id)]
            run_ids = {row["run_id"] for row in runs}
            if any(row["run_id"] and row["run_id"] not in run_ids for row in rows[StageTrace]):
                raise ValueError("Selected traces include unrelated requests")
            if any(row["status"] == "running" for row in rows[StageTrace]):
                raise ValueError("Selected history contains unfinished traces")
            linked = read(WorkTrace)
            if any(row["trace_id"] in trace_ids for row in linked):
                raise ValueError("Selected official history is linked to a private work")

            table = Table("artifacts", metadata, autoload_with=engine)
            paths = set(connection.scalars(select(table.c.path)))
            selected = {path for path in paths if any(path.startswith(f"indexes/{index_id}/")
                        or (path.startswith("parsed/") and path.endswith(f"__{index_id}.jsonl")) for index_id in index_ids)}
            selected.update(artifact_references(runs))
            selected.update(artifact_references(rows[StageTrace]))
            artifacts = {}
            while pending := selected - artifacts.keys():
                path = sorted(pending)[0]
                if path not in paths:
                    raise ValueError(f"Missing referenced artifact: {path}")
                record = dict(connection.execute(select(table).where(table.c.path == path)).mappings().one())
                if record["work_id"] is not None or len(record["payload"]) != record["byte_count"]:
                    raise ValueError(f"Invalid shared artifact: {path}")
                artifacts[path] = record
                if record["format"] == "json":
                    selected.update(artifact_references(json.loads(record["payload"])))
            for run in runs:
                result = json.loads(artifacts[run["result_path"]]["payload"])
                if result["run_id"] != run["run_id"] or result["generation"]["provider"] == "mock":
                    raise ValueError("Selected history includes a mock or mismatched response")
            for index_id in index_ids:
                for filename in ("manifest.json", "chunks.jsonl", "repr.jsonl", "docs.jsonl", "vectors.npy", "vector_manifest.jsonl"):
                    if f"indexes/{index_id}/{filename}" not in artifacts:
                        raise ValueError("Selected index is incomplete")
            rows[Artifact] = list(artifacts.values())
            for model in (ApiKey, PersonalOpenAIKey, RunnerAuth):
                rows[model] = read(model)
        return MigrationPlan(source, submission_id, rows)
    finally:
        engine.dispose()


def backup_database(database: Path, directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as source:
        with sqlite3.connect(directory / "lab.sqlite3") as target:
            source.backup(target)
    (directory / "lab.sqlite3").chmod(0o600)
    for path in (database.parent / ".work-job-key", database.with_name(f".{database.name}.grading-openai-key")):
        if path.exists():
            shutil.copy2(path, directory / path.name)
            (directory / path.name).chmod(0o600)


def apply_migration(plan: MigrationPlan, target: Path, backup: Path, *,
                    remove_runs: tuple[str, ...] = (), remove_jobs: tuple[str, ...] = ()) -> dict:
    target = target.resolve()
    if target == plan.source / "lab.sqlite3":
        raise ValueError("Source and target must differ")
    engine = create_engine(f"sqlite+pysqlite:///{target}", connect_args={"timeout": 30})
    try:
        columns = {col["name"] for col in inspect(engine).get_columns("jobs")}
        if not {"owner", "work_id", "payload", "cancel_requested"} <= columns:
            raise ValueError("Target is not the current ORM schema")
        backup_database(target, backup)
        engine.dispose()
        engine = db.get_engine(target)
        source_cipher = Fernet((plan.source / ".work-job-key").read_bytes())
        personal = []
        try:
            for row in plan.rows[PersonalOpenAIKey]:
                plain = source_cipher.decrypt(row["credential"].encode()).decode()
                owner, separator, key = plain.partition("\0")
                if owner != row["subject"] or not separator or not valid_api_key(key):
                    raise ValueError("Legacy personal key owner or format mismatch")
                personal.append((row, plain))
            grading_source = plan.source / ".lab.sqlite3.grading-openai-key"
            grading = source_cipher.decrypt(grading_source.read_bytes()).decode() if grading_source.exists() else None
            if grading is not None and not valid_api_key(grading):
                raise ValueError("Invalid legacy grading key")
        except (InvalidToken, UnicodeError):
            raise ValueError("Legacy user keys cannot be decrypted with the supplied backup key") from None

        key_path = target.parent / ".work-job-key"
        grading_target = target.with_name(f".{target.name}.grading-openai-key")
        if not key_path.exists():
            with Session(engine) as session:
                if (grading_target.exists() or session.scalar(select(PersonalOpenAIKey.subject).limit(1))
                        or session.scalar(select(Job.credential).where(Job.credential.is_not(None)).limit(1))):
                    raise ValueError("Current encrypted records exist without their encryption key")
            with key_path.open("xb") as stream:
                os.chmod(key_path, 0o600)
                stream.write(Fernet.generate_key())
        cipher = Fernet(key_path.read_bytes())
        result = {**plan.summary(), "inserted": {}, "preserved_current": {}, "removed_smoke_runs": 0, "removed_build_jobs": 0}
        values_by_model = {**plan.rows, PersonalOpenAIKey: [
            {**row, "credential": cipher.encrypt(plain.encode()).decode()} for row, plain in personal]}
        with Session(engine) as session, session.begin():
            session.connection(execution_options={"sqlite_immediate": True})
            if session.scalar(select(Job.job_id).where(Job.status.in_(("queued", "running"))).limit(1)):
                raise ValueError("Stop active jobs before migration")
            if session.scalar(select(AgentSubmission.submission_id).where(AgentSubmission.finished_at.is_(None)).limit(1)):
                raise ValueError("An official evaluation is active")
            for run_id in remove_runs:
                row = session.get(Run, run_id)
                if row is None:
                    continue
                artifact = session.get(Artifact, row.result_path)
                content = json.loads(artifact.payload) if artifact else {}
                if row.created_by != "cli" or row.experiment_id or content.get("generation", {}).get("provider") != "mock":
                    raise ValueError("Refusing to remove a request that is not a deployment smoke test")
                if session.get(WorkTrace, row.trace_id):
                    raise ValueError("Refusing to remove a private work trace")
                session.execute(delete(StageTrace).where(StageTrace.trace_id == row.trace_id))
                session.execute(delete(Artifact).where(or_(Artifact.path == row.result_path,
                    Artifact.path.startswith(f"traces/{row.trace_id}/", autoescape=True))))
                session.delete(row)
                result["removed_smoke_runs"] += 1
            for job_id in remove_jobs:
                row = session.get(Job, job_id)
                if row is None:
                    continue
                if row.owner != "release-operator" or row.kind != "build_index" or row.status != "done" or row.credential:
                    raise ValueError("Refusing to remove a job that is not a completed deployment build")
                session.delete(row)
                result["removed_build_jobs"] += 1
            for model, records in values_by_model.items():
                inserted, preserved = 0, 0
                for record in records:
                    identity = tuple(record[column.name] for column in model.__table__.primary_key)
                    existing = session.get(model, identity[0] if len(identity) == 1 else identity)
                    if existing is not None:
                        if model not in PRESERVE_CURRENT and any(getattr(existing, key) != value for key, value in record.items()):
                            raise ValueError(f"Conflicting historical record in {model.__tablename__}")
                        preserved += 1
                    else:
                        session.add(model(**record))
                        inserted += 1
                session.flush()
                result["inserted"][model.__tablename__] = inserted
                result["preserved_current"][model.__tablename__] = preserved
        if grading is not None and not grading_target.exists():
            with grading_target.open("xb") as stream:
                os.chmod(grading_target, 0o600)
                stream.write(cipher.encrypt(grading.encode()))
        result["grading_key_available"] = grading_target.exists()
        result["status"] = "complete"
        return result
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-backup", required=True, type=Path)
    parser.add_argument("--target-db", required=True, type=Path)
    parser.add_argument("--submission-id", required=True)
    parser.add_argument("--expected-runs", required=True, type=int)
    parser.add_argument("--remove-smoke-run", action="append", default=[])
    parser.add_argument("--remove-build-job", action="append", default=[])
    parser.add_argument("--backup-dir", type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    plan = plan_migration(args.source_backup, args.submission_id, args.expected_runs)
    if args.apply and args.backup_dir is None:
        parser.error("--apply requires --backup-dir")
    report = apply_migration(plan, args.target_db, args.backup_dir,
                             remove_runs=tuple(args.remove_smoke_run), remove_jobs=tuple(args.remove_build_job)) if args.apply else plan.summary()
    args.report.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
