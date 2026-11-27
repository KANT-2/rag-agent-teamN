"""Move everything the old web lab produced into experiment records (docs/agent-platform.md, step 5).

    RAG_DB_READONLY=1 python -m scripts.migrate_to_records --db <lab.sqlite3> --out records [--only experiments,works]

The source DB is opened read-only (RAG_DB_READONLY is set for you), so a live production DB is never written.
Record ids are derived from the original creation time and id, so running again skips what already exists and
parent links between experiments carry over.

Sources
  experiments   web experiments → evaluation records (results.jsonl, stages/*.jsonl, index/*, dataset.jsonl)
  works         step-by-step works → attachment records (work.json, outputs.jsonl, stages.jsonl)
  lab_runs      data-screen runs (PDF/chunking/embedding/search versions) → attachment records
  folders       artifacts/.experiments/<name>/ → attachment records (text files; databases are listed, not copied)
  docs          docs/data/<file>, docs/reports/<file or folder> → attachment records
Prints one JSON summary line per record and a total.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ALL = ("experiments", "works", "lab_runs", "submissions", "runs", "indexes", "index_traces", "catalog", "folders", "docs")
TEXT = (".json", ".jsonl", ".csv", ".md", ".txt", ".log", ".py", ".yaml")
MAX_FILE = 95 * 1024 * 1024
# Copies of the repository checked out inside an experiment folder. The code is in git history already.
CHECKOUT_DIRS = {"app", "frontend", "web", "tests", "node_modules", ".venv", "venv", "__pycache__", ".git", ".pytest_cache"}


def legacy_id(created_at: str | datetime, key: str) -> str:
    moment = created_at if isinstance(created_at, datetime) else datetime.fromisoformat(created_at)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return f"rec_{moment.astimezone(timezone.utc):%Y%m%dT%H%M%S}_{hashlib.sha256(key.encode()).hexdigest()[:8]}"


def safe_part(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\-.]", "_", name).strip("._") or "file"
    return cleaned


def finished(out: Path, record_id: str) -> bool:
    """A directory without record.json is a record that was interrupted while being written: start it over."""
    directory = out / record_id
    if (directory / "record.json").exists():
        return True
    if directory.exists():
        import shutil
        shutil.rmtree(directory)
    return False


def emit(**row) -> None:
    print(json.dumps(row, ensure_ascii=False, default=str), flush=True)


def attachment(out: Path, record_id: str, *, title: str, author: str, created_at: str, source: dict,
               files: dict[str, bytes], notes: str | None = None):
    from app.records.files import RecordWriter, environment
    writer = RecordWriter(out, record_id)
    for path, data in files.items():
        writer.write_bytes(path, data)
    if notes:
        writer.write_text("notes.md", notes)
    return writer.finish(kind="attachment", title=title[:200], author=author, created_at=created_at,
                         agent={"tool": "legacy", "note": source.get("kind")}, environment=environment(),
                         source=source)


def migrate_experiments(out: Path):
    from sqlalchemy import select

    from app.records.export import export_experiment
    from app.storage import db
    from app.storage.models import EvalResult, Experiment, ExperimentNote
    rows = db.rows(select(Experiment.experiment_id, Experiment.created_at, Experiment.owner, Experiment.status,
                          Experiment.git_commit_sha, Experiment.parent_experiment_id).order_by(Experiment.created_at))
    created = {row["experiment_id"]: row["created_at"] for row in rows}
    for row in rows:
        record_id = legacy_id(row["created_at"], "experiment:" + row["experiment_id"])
        if finished(out, record_id):
            emit(kind="experiment", source=row["experiment_id"], record_id=record_id, skipped="exists")
            continue
        if not db.rows(select(EvalResult.run_id).where(EvalResult.experiment_id == row["experiment_id"]).limit(1)):
            published_experiment(out, record_id, row["experiment_id"])
            continue
        parent = row["parent_experiment_id"]
        commit = row["git_commit_sha"] if row["git_commit_sha"] and re.fullmatch(r"[0-9a-f]{40}", row["git_commit_sha"]) else None
        notes = db.rows(select(ExperimentNote).where(ExperimentNote.experiment_id == row["experiment_id"]))
        notes_md = "\n\n".join(f"## {n.get('kind') or 'note'}\n\n```json\n{json.dumps(n, ensure_ascii=False, indent=2, default=str)}\n```"
                               for n in notes) or None
        try:
            manifest = export_experiment(
                row["experiment_id"], out, agent={"tool": "legacy", "note": "웹 실험실에서 실행한 실험"},
                code=({"commit": commit, "dirty": False}, ""), author=row["owner"] or "legacy",
                parent=legacy_id(created[parent], "experiment:" + parent) if parent in created else None,
                source={"kind": "web_experiment"}, notes_md=notes_md, record_id=record_id,
                created_at=row["created_at"], allow_incomplete=True, include_legacy_artifacts=True)
        except Exception as exc:  # noqa: BLE001 - report and continue with the rest
            from app.records.files import safe_remove
            safe_remove(out / record_id)
            emit(kind="experiment", source=row["experiment_id"], error=f"{type(exc).__name__}: {exc}")
            continue
        emit(kind="experiment", source=row["experiment_id"], record_id=record_id, files=len(manifest.files),
             bytes=sum(f.bytes for f in manifest.files.values()))


def published_experiment(out: Path, record_id: str, experiment_id: str) -> None:
    """Experiments a script published as summary + artifacts, without per-question runs."""
    from sqlalchemy import select

    from app.records.files import RecordWriter, environment
    from app.storage import db
    from app.storage.artifacts import read_bytes
    from app.storage.models import Artifact, Experiment
    experiment = db.row(select(Experiment).where(Experiment.experiment_id == experiment_id))
    paths = [r["path"] for r in db.rows(select(Artifact.path).where(Artifact.path.startswith(f"experiments/{experiment_id}/")))]
    if not paths and not experiment.get("summary"):
        emit(kind="experiment", source=experiment_id, skipped=f"결과 없음 ({experiment['status']})")
        return
    writer = RecordWriter(out, record_id)
    writer.write_json("experiment.json", experiment)
    if experiment.get("config_yaml"):
        writer.write_text("config.yaml", experiment["config_yaml"])
    for path in paths:
        name = "/".join(safe_part(part) for part in path.split("/", 2)[2].split("/"))
        writer.write_bytes("files/" + name, read_bytes(path))
    summary = experiment.get("summary") or {}
    manifest = writer.finish(kind="attachment", title=experiment["name"][:200], author=experiment["owner"] or "legacy",
                             created_at=experiment["created_at"], agent={"tool": "legacy", "note": "web_experiment_published"},
                             hypothesis=experiment.get("hypothesis") or experiment.get("purpose") or "",
                             config_hash=experiment.get("pipeline_config_hash"), environment=environment(),
                             metrics={k: v for k, v in summary.items() if isinstance(v, (int, float)) and not isinstance(v, bool)},
                             source={"kind": "web_experiment_published", "experiment_id": experiment_id,
                                     "dataset": experiment.get("dataset_name"), "experiment_status": experiment["status"]})
    emit(kind="experiment", source=experiment_id, record_id=record_id, files=len(manifest.files), published=True)


def migrate_works(out: Path):
    from sqlalchemy import select

    from app.records.export import _resolve
    from app.storage import db
    from app.storage.models import RagWork, WorkOutput, WorkTrace
    from app.storage.trace_records import load_stages
    for work in db.rows(select(RagWork).order_by(RagWork.created_at)):
        record_id = legacy_id(work["created_at"], "work:" + work["work_id"])
        if finished(out, record_id):
            emit(kind="work", source=work["work_id"], record_id=record_id, skipped="exists")
            continue
        outputs = db.rows(select(WorkOutput).where(WorkOutput.work_id == work["work_id"]))
        traces = [row["trace_id"] for row in db.rows(select(WorkTrace.trace_id).where(WorkTrace.work_id == work["work_id"]))]
        from app.records.files import RecordWriter, environment
        writer = RecordWriter(out, record_id)
        writer.write_text("work.json", json.dumps(work, ensure_ascii=False, indent=2, default=str))
        writer.write_jsonl("outputs.jsonl", outputs)
        writer.write_jsonl("stages.jsonl", ({
            "trace_id": stage["trace_id"], "seq": stage["seq"], "stage": stage["stage_name"],
            "operator": stage.get("operator"), "status": stage["status"], "duration_ms": stage.get("duration_ms"),
            "config": stage.get("config_snapshot"), "input": _resolve(stage.get("input_reference")),
            "output": _resolve(stage.get("output_reference")), "error": stage.get("error_message")}
            for trace in traces for stage in load_stages(trace)))
        manifest = writer.finish(kind="attachment", title=f"단계별 작업: {work['name']}"[:200], author=work["owner"],
                                 created_at=work["created_at"], agent={"tool": "legacy", "note": "web_work"},
                                 environment=environment(),
                                 source={"kind": "web_work", "work_id": work["work_id"], "question": work["question"]})
        emit(kind="work", source=work["work_id"], record_id=record_id, files=len(manifest.files))


def migrate_lab_runs(out: Path):
    from sqlalchemy import select

    from app.storage import db
    from app.storage.models import LabRun
    for run in db.rows(select(LabRun).order_by(LabRun.created_at)):
        record_id = legacy_id(run["created_at"], "lab_run:" + run["record_id"])
        if finished(out, record_id):
            emit(kind="lab_run", source=run["record_id"], record_id=record_id, skipped="exists")
            continue
        attachment(out, record_id, title=f"{run['stage']} 버전: {run['label']}", author=run["owner"],
                   created_at=run["created_at"], files={"lab_run.json": json.dumps(run, ensure_ascii=False, indent=2,
                                                                                   default=str).encode()},
                   source={"kind": "web_lab_run", "lab_run_id": run["record_id"], "stage": run["stage"]})
        emit(kind="lab_run", source=run["record_id"], record_id=record_id)


def _run_files(writer, runs):
    from app.records.export import write_stages
    from app.storage.artifacts import read_json

    writer.write_jsonl("runs.jsonl", runs)
    def results():
        for run in runs:
            result = {"run_id": run["run_id"], "question_id": run["question_id"], "question": run["question"],
                      "status": run["status"], "error": run["error"]}
            if run["result_path"]:
                try:
                    result["output"] = read_json(run["result_path"])
                except FileNotFoundError:
                    result["missing_artifact"] = run["result_path"]
            yield result
    writer.write_jsonl("results.jsonl", results())
    write_stages(writer, runs)


def migrate_submissions(out: Path):
    from sqlalchemy import select
    from app.records.export import write_index
    from app.records.files import RecordWriter, environment
    from app.storage import db
    from app.storage.models import AgentSubmission, Run
    for submission in db.rows(select(AgentSubmission).order_by(AgentSubmission.activated_at)):
        sid = submission["submission_id"]
        rid = legacy_id(submission["activated_at"], "submission:" + sid)
        if finished(out, rid):
            emit(kind="submission", source=sid, record_id=rid, skipped="exists")
            continue
        runs = db.rows(select(Run).where(Run.created_by == "submission:" + sid).order_by(Run.created_at, Run.run_id))
        writer = RecordWriter(out, rid)
        writer.write_json("submission.json", submission)
        writer.write_json("config.json", submission["config"])
        _run_files(writer, runs)
        index = write_index(writer, submission["index_version"])
        manifest = writer.finish(kind="attachment", title=f"공식 제출: {submission['work_name']}"[:200],
            author=submission["activated_by"], created_at=submission["activated_at"],
            agent={"tool": "legacy", "note": "web_submission"}, environment=environment(),
            code={"commit": submission["commit_sha"]} if re.fullmatch(r"[0-9a-f]{40}", submission["commit_sha"]) else {},
            config_hash=submission["config_hash"], index=index,
            metrics={"runs": len(runs), "successful_runs": sum(r["status"] == "ok" for r in runs)},
            source={"kind": "web_submission", "submission_id": sid, "work_id": submission["work_id"]})
        emit(kind="submission", source=sid, record_id=rid, runs=len(runs), files=len(manifest.files))


def migrate_runs(out: Path):
    """Keep older experiment attempts and queries not represented by an experiment or submission record."""
    from sqlalchemy import select
    from app.records.files import RecordWriter, environment
    from app.storage import db
    from app.storage.models import AgentSubmission, EvalResult, Experiment, Run
    covered = {r["run_id"] for r in db.rows(select(EvalResult.run_id)
        .join(Experiment, Experiment.experiment_id == EvalResult.experiment_id)
        .outerjoin(Run, Run.run_id == EvalResult.run_id).where(Run.experiment_attempt.is_(Experiment.active_attempt)))}
    submissions = {"submission:" + r["submission_id"] for r in db.rows(select(AgentSubmission.submission_id))}
    for run in db.rows(select(Run).order_by(Run.created_at, Run.run_id)):
        if run["run_id"] in covered or run["created_by"] in submissions:
            continue
        rid = legacy_id(run["created_at"], "run:" + run["run_id"])
        if finished(out, rid):
            emit(kind="run", source=run["run_id"], record_id=rid, skipped="exists")
            continue
        writer = RecordWriter(out, rid)
        _run_files(writer, [run])
        writer.finish(kind="attachment", title=f"질의 실행: {run['question'] or run['run_id']}"[:200],
            author=run["created_by"] or "legacy", created_at=run["created_at"],
            agent={"tool": "legacy", "note": "web_run"}, environment=environment(),
            config_hash=run["pipeline_config_hash"], source={"kind": "web_run", "run_id": run["run_id"],
                "experiment_id": run["experiment_id"], "index_version": run["index_version"]})
        emit(kind="run", source=run["run_id"], record_id=rid)


def migrate_indexes(out: Path):
    from sqlalchemy import select
    from app.records.export import write_index
    from app.records.files import RecordWriter, environment
    from app.storage import db
    from app.storage.models import IndexVersionRecord
    for row in db.rows(select(IndexVersionRecord).order_by(IndexVersionRecord.created_at)):
        rid = legacy_id(row["created_at"], "index:" + row["index_version"])
        if finished(out, rid):
            emit(kind="index", source=row["index_version"], record_id=rid, skipped="exists")
            continue
        writer = RecordWriter(out, rid)
        writer.write_json("index_version.json", row)
        index = write_index(writer, row["index_version"])
        writer.finish(kind="attachment", title=f"색인 버전: {row['index_version']}", author=row["created_by"] or "legacy",
            created_at=row["created_at"], agent={"tool": "legacy", "note": "web_index"}, environment=environment(),
            index=index, source={"kind": "web_index", "index_version": row["index_version"], "status": row["status"]})
        emit(kind="index", source=row["index_version"], record_id=rid)


def migrate_catalog(out: Path):
    """Preserve research metadata and referenced manual inputs; omit credentials, authentication and caches."""
    from sqlalchemy import inspect, text
    from app.records.files import RecordWriter, environment
    from app.storage import db
    tables = ("experiments", "experiment_notes", "experiment_note_revisions", "runs", "eval_results",
              "rag_work", "rag_work_outputs", "work_traces", "lab_runs", "index_versions", "index_build_heads",
              "input_blobs", "version_aliases", "jobs", "job_checkpoints", "stage_traces")
    with db.get_engine().connect() as connection:
        created = connection.exec_driver_sql("SELECT min(created_at) FROM experiments").scalar() or "1970-01-01T00:00:00+00:00"
        rid = legacy_id(created, "database:research-catalog")
        if finished(out, rid):
            emit(kind="catalog", source="research_metadata", record_id=rid, skipped="exists")
            return
        writer = RecordWriter(out, rid)
        inspector = inspect(connection)
        available = set(inspector.get_table_names())
        counts = {}
        for table in tables:
            if table not in available:
                continue
            columns = [c['name'] for c in inspector.get_columns(table) if c['name'] != 'credential']
            quoted = ','.join('"' + c + '"' for c in columns)
            rows = connection.execute(text(f'SELECT {quoted} FROM "{table}"')).mappings()
            counts[table] = writer.write_jsonl(f"files/tables/{table}.jsonl", (dict(row) for row in rows))
        # Metadata columns precede the large payload; reading the trailing work_id would traverse every BLOB.
        rows = connection.exec_driver_sql("SELECT path,category,format,byte_count,updated_at FROM artifacts ORDER BY path").mappings()
        counts['artifacts'] = writer.write_jsonl("files/tables/artifacts.jsonl", (dict(row) for row in rows))
    writer.finish(kind="attachment", title="기존 DB 연구 메타데이터·메모 이력·직접 입력 원문", author="legacy",
        created_at=created, agent={"tool": "legacy", "note": "research_catalog"}, environment=environment(),
        metrics=counts, source={"kind": "research_catalog", "excluded": ["credentials", "authentication", "cache_entries"]})
    emit(kind="catalog", source="research_metadata", record_id=rid, tables=counts)


def migrate_index_traces(out: Path):
    """Restore saved build-stage inputs/outputs as separate immutable reproduction evidence."""
    from sqlalchemy import select
    from app.records.export import _resolve
    from app.records.files import RecordWriter, environment
    from app.storage import db
    from app.storage.models import IndexVersionRecord
    from app.storage.trace_records import load_stages
    for index in db.rows(select(IndexVersionRecord).where(IndexVersionRecord.trace_id.is_not(None))):
        rid = legacy_id(index['created_at'], 'index_trace:' + index['index_version'])
        if finished(out, rid):
            emit(kind='index_trace', source=index['index_version'], record_id=rid, skipped='exists')
            continue
        stages = load_stages(index['trace_id'])
        if not stages:
            continue
        writer = RecordWriter(out, rid)
        writer.write_json('index_version.json', index)
        writer.write_jsonl('stages/document_processing.jsonl', ({
            'seq': s['seq'], 'stage': s['stage_name'], 'operator': s.get('operator'), 'status': s['status'],
            'duration_ms': s.get('duration_ms'), 'config': s.get('config_snapshot'),
            'input': _resolve(s.get('input_reference')), 'output': _resolve(s.get('output_reference')),
            'error': s.get('error_message'), 'cache_hit': s.get('cache_hit')
        } for s in stages))
        manifest = writer.finish(kind='attachment', title='재현 자료: 문서 처리 단계별 입출력', author=index['created_by'] or 'legacy',
            created_at=index['created_at'], environment=environment(),
            source={'kind':'index_trace_evidence','index_version':index['index_version']},
            index={'index_version':index['index_version'],'chunks':index['chunk_count'],'dim':index['embedding_dim']},
            metrics={'stages':len(stages)})
        emit(kind='index_trace', source=index['index_version'], record_id=rid, bytes=sum(f.bytes for f in manifest.files.values()))


def _date_of(name: str, path: Path) -> datetime:
    if match := re.search(r"(20\d{2})-?(\d{2})-?(\d{2})", name):
        return datetime(int(match[1]), int(match[2]), int(match[3]), tzinfo=timezone.utc)
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)


def migrate_folders(out: Path, root: Path):
    base = root / "artifacts" / ".experiments"
    for folder in sorted(p for p in base.iterdir() if p.is_dir()) if base.exists() else []:
        record_id = legacy_id(_date_of(folder.name, folder), "folder:" + folder.name)
        if finished(out, record_id):
            emit(kind="folder", source=folder.name, record_id=record_id, skipped="exists")
            continue
        files, skipped, checkouts = {}, [], {}
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            parts = path.relative_to(folder).parts
            if checkout := next((part for part in parts[:-1] if part in CHECKOUT_DIRS), None):
                key = "/".join(parts[:parts.index(checkout) + 1])
                entry = checkouts.setdefault(key, {"path": key + "/", "files": 0, "bytes": 0, "reason": "저장소 코드 사본"})
                entry["files"] += 1
                entry["bytes"] += path.stat().st_size
                continue
            relative = "/".join(safe_part(part) for part in parts)
            if path.suffix not in TEXT or path.stat().st_size > MAX_FILE:
                skipped.append({"path": str(path.relative_to(folder)), "bytes": path.stat().st_size})
                continue
            files["files/" + relative] = path.read_bytes()
        manifest = attachment(out, record_id, title=f"에이전트 실험 폴더: {folder.name}", author="legacy",
                              created_at=_date_of(folder.name, folder).isoformat(), files=files,
                              source={"kind": "experiment_folder", "folder": f"artifacts/.experiments/{folder.name}",
                                      "not_copied": skipped + list(checkouts.values())})
        emit(kind="folder", source=folder.name, record_id=record_id, files=len(manifest.files), not_copied=len(skipped))


def migrate_docs(out: Path, root: Path):
    """docs/data/<file> (analysis outputs) and docs/reports/<file or folder> (written reports): one record each."""
    for folder, kind, label in (("data", "docs_data", "분석 자료"), ("reports", "docs_report", "실험 보고서")):
        base = root / "docs" / folder
        for entry in sorted(base.iterdir()) if base.exists() else []:
            key = "docs:" + entry.name if folder == "data" else f"docs/{folder}:{entry.name}"
            record_id = legacy_id(_date_of(entry.name, entry), key)
            if finished(out, record_id):
                emit(kind="docs", source=entry.name, record_id=record_id, skipped="exists")
                continue
            paths = sorted(p for p in entry.rglob("*") if p.is_file()) if entry.is_dir() else [entry]
            files = {"files/" + "/".join(safe_part(part) for part in path.relative_to(entry.parent).parts): path.read_bytes()
                     for path in paths if path.suffix in TEXT}
            if not files:
                emit(kind="docs", source=entry.name, skipped="텍스트 파일이 아님")
                continue
            attachment(out, record_id, title=f"{label}: {entry.stem}", author="legacy",
                       created_at=_date_of(entry.name, entry).isoformat(), files=files,
                       source={"kind": kind, "path": f"docs/{folder}/{entry.name}"})
            emit(kind="docs", source=entry.name, record_id=record_id)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", required=True, help="원본 lab.sqlite3 (읽기 전용으로 연다)")
    ap.add_argument("--out", default="records")
    ap.add_argument("--root", default=".", help="artifacts/.experiments, docs/data, docs/reports 를 찾을 저장소 경로")
    ap.add_argument("--only", default=",".join(ALL))
    args = ap.parse_args(argv)
    os.environ["RAG_DB_PATH"] = str(Path(args.db).resolve())
    os.environ["RAG_DB_READONLY"] = "1"
    from app.config import get_settings
    get_settings.cache_clear()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    chosen = [part.strip() for part in args.only.split(",") if part.strip()]
    if unknown := set(chosen) - set(ALL):
        sys.exit(f"알 수 없는 대상: {', '.join(sorted(unknown))}")
    root = Path(args.root)
    steps = {"experiments": lambda: migrate_experiments(out), "works": lambda: migrate_works(out),
             "lab_runs": lambda: migrate_lab_runs(out), "submissions": lambda: migrate_submissions(out),
             "runs": lambda: migrate_runs(out), "indexes": lambda: migrate_indexes(out),
             "index_traces": lambda: migrate_index_traces(out),
             "catalog": lambda: migrate_catalog(out), "folders": lambda: migrate_folders(out, root),
             "docs": lambda: migrate_docs(out, root)}
    for name in chosen:
        steps[name]()
    total = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    emit(total_records=sum(1 for p in out.iterdir() if (p / "record.json").exists()), total_bytes=total)


if __name__ == "__main__":
    main()
