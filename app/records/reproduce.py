"""Server reproduction: run a shared record again from its own commit, then compare.

1. Fetch the record's commit into a bare mirror (artifacts/record_store/repo.git) and check it out as a
   detached worktree. Apply code.diff.
2. In that worktree run `python -m lab run --replay <record>` with an isolated DB and artifact directory,
   the server's PDFs and the requester's personal OpenAI key. Nothing from the shared lab DB is reused.
3. Store the replay as a reproduction record and compare (app/records/compare.py).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import NoResultFound

from app.config import OPENAI_API_BASE_URL, PipelineConfig, get_settings
from app.errors import Conflict
from app.observability.tracer import new_id
from app.records import gitrepo, store
from app.records.compare import DEFAULT_TOLERANCE, reproduction_verdict
from app.records.files import read_jsonl_page
from app.records.schema import Manifest
from app.schemas.models import utcnow
from app.storage import db
from app.storage.models import ExperimentRecord, RecordReproduction
from app.workers import queue
from app.workers.queue import checkpoint

KIND = queue.REPRODUCE_RECORD
CLI_PATH = "lab/__main__.py"
RUN_TIMEOUT_S = 6 * 3600


def request(record_id: str, owner: str, tolerance: float | None = None, *, key: str | None = None) -> dict[str, Any]:
    with db.transaction():
        record = store.get_record(record_id)
        manifest = Manifest.model_validate(record["manifest"])
        if record["reproduction_of"]:
            raise Conflict("재현 실행 기록은 다시 재현하지 않습니다. 원 기록을 재현해 주세요.")
        if not manifest.runnable or not manifest.code.commit:
            raise Conflict("설정·데이터셋·커밋이 모두 있는 평가 기록만 재현할 수 있습니다.")
        active = db.row(select(RecordReproduction.reproduction_id, RecordReproduction.job_id)
                        .where(RecordReproduction.record_id == record_id,
                               RecordReproduction.requested_by == owner,
                               RecordReproduction.status.in_(("queued", "running"))))
        if active:
            return {"reproduction_id": active['reproduction_id'], "job_id": active['job_id'],
                    "record_id": record_id, "status": "queued", "existing": True}
        from app.records.execution_keys import require_personal_key
        from app.replays.store import graph
        require_personal_key(PipelineConfig.from_yaml_str(store.config_text(record_id)), manifest.generate,
                             key, prebuilt=bool(graph(record)))
        reproduction_id = new_id("repro")
        job = queue.enqueue(KIND, {"record_id": record_id, "reproduction_id": reproduction_id,
                                   "tolerance": DEFAULT_TOLERANCE if tolerance is None else tolerance}, owner, key=key)
        db.add(RecordReproduction(reproduction_id=reproduction_id, record_id=record_id, requested_by=owner,
                                  requested_at=utcnow().isoformat(), job_id=job["job_id"], status="queued"))
        db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id == record_id)
                   .values(reproduction="reproducing"))
    return {"reproduction_id": reproduction_id, "job_id": job["job_id"], "record_id": record_id, "status": "queued"}


# ---- git ---------------------------------------------------------------------------------------------------

def checkout(commit: str, diff: Path | None, destination: Path) -> Path:
    """Detached worktree of the record's code commit with code.diff applied. LFS files stay pointers."""
    repo = gitrepo.ensure_commit(commit)
    gitrepo.run(["worktree", "add", "--detach", "-f", str(destination), commit], repo)
    if diff is not None:
        applied = gitrepo.run(["apply", "--whitespace=nowarn", str(diff)], destination, check=False)
        if applied.returncode:
            raise RuntimeError(f"code.diff 를 적용하지 못했습니다: {applied.stderr.decode('utf-8', 'replace').strip()[:500]}")
    if not (destination / CLI_PATH).exists():
        raise RuntimeError("이 커밋과 code.diff 에는 lab CLI 가 없어 서버에서 재현할 수 없습니다.")
    return destination


def remove_worktree(path: Path) -> None:
    repo = gitrepo.mirror_path()
    if (repo / "HEAD").exists():
        gitrepo.run(["worktree", "remove", "--force", str(path)], repo, check=False)
        gitrepo.run(["worktree", "prune"], repo, check=False)
    shutil.rmtree(path, ignore_errors=True)


# ---- run -----------------------------------------------------------------------------------------------------

def materialize(record_id: str, destination: Path) -> Path:
    """The record files a replay reads (everything except the large index and stage outputs)."""
    record = store.get_record(record_id)
    target = destination / record_id
    target.mkdir(parents=True)
    for path in record["manifest"]["files"]:
        if path.startswith(("stages/", "index/")):
            continue
        file = target / path
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(store.file_path(record_id, path), file)
    (target / "record.json").write_text(json.dumps(record["manifest"], ensure_ascii=False), encoding="utf-8")
    return target


def run_replay(code: Path, record_dir: Path, work: Path, openai_api_key: str | None,
               progress=lambda message: None) -> Path:
    settings = get_settings()
    env = {name: value for name, value in os.environ.items()
           if not name.startswith(("RAG_", "QDRANT_", "LAB_", "OPENAI_"))}
    env.update({"RAG_SKIP_DOTENV": "1", "RAG_DATA_DIR": str(settings.data_dir),
                "RAG_ARTIFACT_DIR": str(work / "artifacts"), "RAG_DB_PATH": str(work / "artifacts" / "lab.sqlite3"),
                "LAB_AGENT": "human", "LAB_OWNER": "lab-server", "PYTHONDONTWRITEBYTECODE": "1"})
    if openai_api_key:
        env.update(OPENAI_API_KEY=openai_api_key, OPENAI_BASE_URL=OPENAI_API_BASE_URL)
    env.pop("PYTHONPATH", None)
    log = work / "replay.log"
    with log.open("w", encoding="utf-8") as stderr:
        process = subprocess.Popen([sys.executable, "-m", "lab", "run", "--replay", str(record_dir),
                                    "--out", str(work / "out")], cwd=code, env=env,
                                   stdout=subprocess.PIPE, stderr=stderr, text=True)
        started = time.monotonic()
        try:
            while process.poll() is None:
                checkpoint()
                if time.monotonic() - started > RUN_TIMEOUT_S:
                    raise TimeoutError("재현 실행이 시간 제한을 넘었습니다.")
                time.sleep(1)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        stdout = process.stdout.read() if process.stdout else ""
    if process.returncode:
        tail = log.read_text(encoding="utf-8", errors="replace")[-2000:]
        raise RuntimeError(f"재현 실행이 실패했습니다 (exit {process.returncode}).\n{tail}")
    return Path(json.loads(stdout)["path"])


def _finish(reproduction_id: str, record_id: str, status: str, record_state: str, **values: Any) -> None:
    with db.transaction():
        db.execute(update(RecordReproduction).where(RecordReproduction.reproduction_id == reproduction_id)
                   .values(finished_at=utcnow().isoformat(), status=status, **values))
        active = db.scalar(select(RecordReproduction.reproduction_id).where(
            RecordReproduction.record_id == record_id, RecordReproduction.status.in_(("queued", "running"))).limit(1))
        db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id == record_id)
                   .values(reproduction="reproducing" if active else record_state))


def _previous_state(record_id: str, reproduction_id: str) -> str:
    """The record's verdict before this attempt, so a cancelled attempt does not erase an earlier result."""
    last = db.row(select(RecordReproduction.status).where(
        RecordReproduction.record_id == record_id, RecordReproduction.reproduction_id != reproduction_id,
        RecordReproduction.status.in_(("reproduced", "diverged", "failed")))
        .order_by(RecordReproduction.finished_at.desc()))
    return last["status"] if last else "shared"


def execute(job: dict[str, Any], key: str | None, progress) -> dict[str, Any]:
    payload = job["payload"]
    record_id, reproduction_id = payload["record_id"], payload["reproduction_id"]
    db.execute(update(RecordReproduction).where(RecordReproduction.reproduction_id == reproduction_id)
               .values(status="running"))
    work = Path(tempfile.mkdtemp(prefix=f"{reproduction_id}-", dir=store.store_dir() / "staging"))
    code = work / "code"
    try:
        record = store.get_record(record_id)
        manifest = Manifest.model_validate(record["manifest"])
        from app.replays.store import graph
        from app.records.execution_keys import require_personal_key
        require_personal_key(PipelineConfig.from_yaml_str(store.config_text(record_id)), manifest.generate,
                             key, prebuilt=bool(graph(record)))
        if graph(record):
            from app.replays.execution import run
            replay = run(record_id, job['owner'], work, key, progress)
        else:
            progress(f"커밋 {manifest.code.commit[:12]} 준비")
            diff = store.file_path(record_id, "code.diff") if "code.diff" in manifest.files else None
            checkout(manifest.code.commit, diff, code)
            progress("기록 설정·데이터셋으로 다시 실행")
            replay = run_replay(code, materialize(record_id, work / "input"), work, key, progress)
        progress("결과 비교")
        if graph(record):
            from app.replays.export import from_record
            from app.replays.store import ingest_local
            converted = from_record(replay, work / 'assets', parent=record_id)
            replay_manifest = ingest_local(work / 'assets', converted['id'], job['owner'], reproduction_of=record_id)
        else:
            replay_manifest = store.ingest_directory(replay, job["owner"], reproduction_of=record_id)
        verdict = reproduction_verdict(manifest.metrics, replay_manifest.metrics,
                                       store.all_rows(record_id, "results.jsonl"),
                                       read_jsonl_page(replay / "results.jsonl", 0, 10**9),
                                       tolerance=payload.get("tolerance", DEFAULT_TOLERANCE))
        _finish(reproduction_id, record_id, verdict["status"], verdict["status"], comparison=verdict,
                result_record_id=replay_manifest.record_id)
        return {"status": verdict["status"], "reproduction_record_id": replay_manifest.record_id,
                "reasons": verdict["reasons"][:10]}
    except Exception as exc:  # noqa: BLE001 - recorded on the reproduction, then re-raised for the job
        cancelled = type(exc).__name__ == "JobCancelled"
        _finish(reproduction_id, record_id, "cancelled" if cancelled else "failed",
                _previous_state(record_id, reproduction_id) if cancelled else "failed",
                error=(f"{type(exc).__name__}: {exc}".replace(key, "***") if key else f"{type(exc).__name__}: {exc}")[:4000])
        raise
    finally:
        remove_worktree(code)
        shutil.rmtree(work, ignore_errors=True)


def get(reproduction_id: str) -> dict[str, Any]:
    row = db.row(select(RecordReproduction).where(RecordReproduction.reproduction_id == reproduction_id))
    if row is None:
        raise NoResultFound("재현 기록을 찾을 수 없습니다.")
    return row
