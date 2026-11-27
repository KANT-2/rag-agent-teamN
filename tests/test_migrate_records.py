"""Legacy lab data → experiment records, reading the source DB without writing to it."""
from __future__ import annotations

import hashlib
import io
import json
from contextlib import redirect_stdout

from tests.conftest import write_dataset


def digest(paths) -> str:
    h = hashlib.sha256()
    for path in paths:
        if path.exists():
            h.update(path.read_bytes())
    return h.hexdigest()


def run(argv) -> list[dict]:
    from scripts.migrate_to_records import main
    out = io.StringIO()
    with redirect_stdout(out):
        main(argv)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_migration_exports_results_stages_and_attachments_read_only(lab_env, test_cfg, monkeypatch):
    from app.experiments.runner import create_experiment, run_experiment
    from app.records.files import load_manifest, verify
    from app.storage import db
    from app.config import get_settings
    write_dataset(lab_env, [{"question_id": "q1", "question": "용지 걸림", "gold_pdf_pages": [2]}], "smoke")
    base = create_experiment("기준", "alice@example.com", test_cfg, "smoke", hypothesis="dense 기준")
    run_experiment(base)
    child = create_experiment("자식", "alice@example.com", test_cfg, "smoke", parent_experiment_id=base)
    run_experiment(child)
    create_experiment("결과 없음", "alice@example.com", test_cfg, "smoke")
    published = create_experiment("스크립트로 올린 실험", "bob@example.com", test_cfg, "smoke")
    from sqlalchemy import update
    from app.storage.artifacts import write_json
    from app.storage.models import Experiment
    db.execute(update(Experiment).where(Experiment.experiment_id == published).values(status="done", summary={"hit@5": 0.9}))
    write_json(f"experiments/{published}/paired_metrics.json", {"delta": 0.1})
    root = lab_env / "repo"
    (root / "artifacts" / ".experiments" / "probe-20261126").mkdir(parents=True)
    (root / "artifacts" / ".experiments" / "probe-20261126" / "summary.json").write_text('{"hit":1}')
    (root / "artifacts" / ".experiments" / "probe-20261126" / "cache.sqlite").write_bytes(b"x")
    (root / "artifacts" / ".experiments" / "probe-20261126" / "app" / "core").mkdir(parents=True)
    (root / "artifacts" / ".experiments" / "probe-20261126" / "app" / "core" / "x.py").write_text("x = 1\n")
    (root / "artifacts" / ".experiments" / "probe-20261126" / "scripts").mkdir()
    (root / "artifacts" / ".experiments" / "probe-20261126" / "scripts" / "probe.py").write_text("print(1)\n")
    (root / "docs" / "data").mkdir(parents=True)
    (root / "docs" / "data" / "gap-review-2026-11-25.csv").write_text("a,b\n1,2\n")
    (root / "docs" / "reports" / "agent-20261125").mkdir(parents=True)
    (root / "docs" / "reports" / "agent-20261125" / "README.md").write_text("# agent\n")
    (root / "docs" / "reports" / "quality-2026-11-24.md").write_text("# quality\n")

    database = get_settings().db_path
    files = [database, database.with_name(database.name + "-wal")]
    before = digest(files)
    db._engine.cache_clear()
    monkeypatch.setenv("RAG_DB_READONLY", "1")
    monkeypatch.setenv("RAG_DB_PATH", str(database))
    out = lab_env / "records"
    (out / "rec_20200101T000000_deadbeef").mkdir(parents=True)  # interrupted earlier: no record.json
    rows = run(["--db", str(database), "--out", str(out), "--root", str(root)])
    db._engine.cache_clear()
    assert digest(files) == before
    assert (out / "rec_20200101T000000_deadbeef").exists()  # unrelated ids are left alone

    experiments = [r for r in rows if r.get("kind") == "experiment"]
    made = {r["source"]: r["record_id"] for r in experiments if "record_id" in r}
    assert set(made) == {base, child, published}
    script = verify(out / made[published])
    assert script.kind == "attachment" and script.metrics == {"hit@5": 0.9} and "files/paired_metrics.json" in script.files
    assert any("결과 없음" in (r.get("skipped") or "") for r in experiments)
    parent, kid = load_manifest(out / made[base]), verify(out / made[child])
    assert kid.parent == parent.record_id and "agent" not in kid.dump() and parent.hypothesis == "dense 기준"
    assert kid.files["results.jsonl"].rows == 1 and any(p.startswith("stages/") for p in kid.files)
    assert kid.runnable and kid.source["kind"] == "web_experiment"
    folder = next(r for r in rows if r.get("kind") == "folder")
    manifest = verify(out / folder["record_id"])
    assert "files/summary.json" in manifest.files and "files/scripts/probe.py" in manifest.files
    assert not any(p.startswith("files/app/") for p in manifest.files)
    assert {item["path"] for item in manifest.source["not_copied"]} == {"cache.sqlite", "app/"}
    docs = {r["source"]: r for r in rows if r.get("kind") == "docs"}
    assert verify(out / docs["gap-review-2026-11-25.csv"]["record_id"]).created_at.date().isoformat() == "2026-11-25"
    report = verify(out / docs["agent-20261125"]["record_id"])
    assert "files/agent-20261125/README.md" in report.files and report.source["kind"] == "docs_report"
    assert verify(out / docs["quality-2026-11-24.md"]["record_id"]).title == "실험 보고서: quality-2026-11-24"

    again = run(["--db", str(database), "--out", str(out), "--root", str(root)])
    db._engine.cache_clear()
    assert all(r.get("skipped") for r in again if r.get("kind") and r.get("source") in made)
    assert again[-1]["total_records"] == rows[-1]["total_records"]


def test_migration_keeps_submission_queries_old_attempts_and_metadata(lab_env, monkeypatch):
    from app.config import get_settings
    from app.records.files import verify
    from app.storage import db
    from app.storage.artifacts import write_json
    from app.storage.models import AgentSubmission, InputBlob, Job, Run

    stamp = "2026-11-27T00:00:00+00:00"
    db.add(AgentSubmission(submission_id="sub_old", work_id="work_old", work_name="기존 제출", revision=1,
        index_version="missing_index", commit_sha="a" * 40, config_hash="hash", config={},
        endpoint="https://example.com", activated_at=stamp, activated_by="alice@example.com"))
    for rid, owner, experiment in [("official", "submission:sub_old", None), ("older", "alice", "exp_old")]:
        path = f"runs/{rid}/output.json"
        write_json(path, {"answer": rid})
        db.add(Run(run_id=rid, trace_id=rid, question="기존 질문", question_id="q1", created_at=stamp,
                   created_by=owner, experiment_id=experiment, experiment_attempt="old_attempt", status="ok",
                   result_path=path, summary={}))
    db.add(InputBlob(sha256="input", text="직접 입력 원문", chars=8, created_at=stamp))
    db.add(Job(job_id="queued", kind="reproduce_record", owner="alice", payload={}, progress={},
               created_at=stamp, updated_at=stamp, status="queued", credential="never-export-this-secret"))
    database = get_settings().db_path
    before = digest([database, database.with_name(database.name + "-wal")])
    db._engine.cache_clear()
    monkeypatch.setenv("RAG_DB_READONLY", "1")
    out = lab_env / "migration"
    rows = run(["--db", str(database), "--out", str(out), "--only", "submissions,runs,catalog"])
    db._engine.cache_clear()
    assert digest([database, database.with_name(database.name + "-wal")]) == before
    submissions = [r for r in rows if r.get("kind") == "submission"]
    assert len(submissions) == 1 and submissions[0]["runs"] == 1
    submission = verify(out / submissions[0]["record_id"])
    assert submission.source["submission_id"] == "sub_old" and submission.metrics["successful_runs"] == 1
    assert json.loads((out / submission.record_id / "results.jsonl").read_text())["output"]["answer"] == "official"
    older = [r for r in rows if r.get("kind") == "run"]
    assert len(older) == 1 and older[0]["source"] == "older"
    verify(out / older[0]["record_id"])
    catalog = verify(out / next(r["record_id"] for r in rows if r.get("kind") == "catalog"))
    assert "직접 입력 원문" in (out / catalog.record_id / "files/tables/input_blobs.jsonl").read_text()
    job = json.loads((out / catalog.record_id / "files/tables/jobs.jsonl").read_text())
    assert "credential" not in job and "never-export-this-secret" not in str(job)
