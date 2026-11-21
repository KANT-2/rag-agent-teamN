"""A saved hands-on RAG work session and its immutable stage outputs."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Annotated, Callable

from pydantic import BaseModel, Field, StringConstraints, TypeAdapter

from app.config import ChunkingSpec, PipelineConfig
from app.experiments import setup, stages
from app.observability.tracer import Tracer, new_id
from app.pipeline.offline import dataset_version, list_pdfs
from app.pipeline.work_steps import DEPENDENCIES, StepExecution, pipeline_config
from app.schemas.models import utcnow
from app.storage import db

DictPayload = TypeAdapter(dict)
QuestionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


class WorkRequest(BaseModel):
    source_file: str
    question: QuestionText
    name: Title = ""


class StepRequest(BaseModel):
    revision: int = Field(ge=0)
    config: dict


class ComparisonRequest(BaseModel):
    revision: int = Field(ge=0)
    name: Title = ""


class Conflict(ValueError):
    pass


def _now() -> str:
    return utcnow().isoformat()


def catalog() -> dict:
    base = setup.baseline()
    return {"workflow": stages.templates(base), "config": base.model_dump(),
            "documents": [path.name for path in list_pdfs()]}


def _references(owner: str) -> list[dict]:
    return db.query("SELECT * FROM rag_work WHERE owner=? ORDER BY updated_at DESC LIMIT 100",
                    (owner,), json_cols=("state", "comparison"))


def _work(work_id: str, owner: str) -> dict:
    row = db.get_conn().execute("SELECT * FROM rag_work WHERE work_id=? AND owner=?", (work_id, owner)).fetchone()
    record = db.row_to_dict(row, ("state", "comparison"))
    if record is None:
        raise KeyError("작업을 찾을 수 없습니다.")
    return record


def _output(attempt_id: str, *, payload: bool = False) -> dict:
    columns = "*" if payload else "attempt_id, config, summary, trace_id"
    row = db.get_conn().execute(f"SELECT {columns} FROM rag_work_outputs WHERE attempt_id=?", (attempt_id,)).fetchone()
    return db.row_to_dict(row, ("config", "summary", "payload"))


def _overview(work: dict) -> dict:
    outputs = work["state"]["outputs"]
    result = {key: work[key] for key in ("work_id", "name", "source_file", "question", "updated_at", "revision")}
    result.update(
        completed=list(outputs),
        ready=[key for key, deps in DEPENDENCIES.items() if all(dep in outputs for dep in deps)],
        next_stage=next((key for key in stages.BY_KEY if key not in outputs), None),
        comparison={key: work["comparison"][key] for key in ("name", "work_id")} if work["comparison"] else None,
        job=latest_job(work["work_id"]),
    )
    return result


def list_work(owner: str) -> list[dict]:
    return [_overview(work) for work in _references(owner)]


def get_work(work_id: str, owner: str) -> dict:
    return _overview(_work(work_id, owner))


def _insert(owner: str, name: str, source_file: str, source_version: str, question: str,
            state: dict, comparison: dict | None = None) -> dict:
    work_id, now = new_id("work"), _now()
    db.get_conn().execute(
        "INSERT INTO rag_work (work_id, owner, name, source_file, source_version, question, "
        "created_at, updated_at, state, comparison) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (work_id, owner, name, source_file, source_version, question, now, now, db.dumps(state),
         db.dumps(comparison) if comparison else None),
    )
    return get_work(work_id, owner)


def create(req: WorkRequest, owner: str) -> dict:
    pdf = next((path for path in list_pdfs() if path.name == req.source_file), None)
    if pdf is None:
        raise KeyError("PDF를 찾을 수 없습니다.")
    base = setup.baseline()
    state = {"configs": {item["key"]: item["config"] for item in stages.templates(base)},
             "outputs": {}, "base": base.model_dump()}
    return _insert(owner, req.name or req.question[:100], pdf.name, dataset_version([pdf]), req.question, state)


def _check_revision(work: dict, revision: int) -> None:
    if work["revision"] != revision:
        raise Conflict("다른 탭에서 작업이 바뀌었습니다. 새로고침 후 다시 실행하세요.")


def compare(work_id: str, owner: str, req: ComparisonRequest) -> dict:
    work = _work(work_id, owner)
    _check_revision(work, req.revision)
    if "validation" not in work["state"]["outputs"]:
        raise ValueError("인용 검증까지 진행한 뒤 비교 작업을 만드세요.")
    baseline = {"work_id": work_id, "name": work["name"], "outputs": work["state"]["outputs"]}
    return _insert(owner, req.name or f"{work['name'][:110]} · 비교 B", work["source_file"],
                   work["source_version"], work["question"], work["state"], baseline)


def _page(attempt_id: str | None, offset: int, limit: int) -> dict | None:
    if attempt_id is None:
        return None
    record = _output(attempt_id, payload=True)
    rows = record.pop("payload").get("rows", [])
    record.update(rows=rows[offset:offset + limit], total=len(rows))
    return record


def detail(work_id: str, owner: str, stage: str, offset: int, limit: int) -> dict:
    if stage not in stages.BY_KEY:
        raise KeyError("단계를 찾을 수 없습니다.")
    work = _work(work_id, owner)
    state = work["state"]
    outputs = state["outputs"]
    baseline = work["comparison"]["outputs"] if work["comparison"] else {}
    return {
        "stage": stage, "revision": work["revision"], "config": state["configs"][stage],
        "inputs": [{"stage": parent, "summary": _output(outputs[parent])["summary"] if parent in outputs else None}
                   for parent in DEPENDENCIES[stage]],
        "result": _page(outputs.get(stage), offset, limit),
        "baseline": _page(baseline.get(stage), offset, limit) if baseline.get(stage) != outputs.get(stage) else None,
        "matches_baseline": stage in baseline and baseline.get(stage) == outputs.get(stage),
    }


def _invalidate(outputs: dict, stage: str) -> list[str]:
    affected = {stage}
    invalidated = []
    for candidate, parents in DEPENDENCIES.items():
        if any(parent in affected for parent in parents):
            affected.add(candidate)
            if candidate in outputs:
                del outputs[candidate]
                invalidated.append(candidate)
    return invalidated


def _check_step(work: dict, stage: str, req: StepRequest) -> None:
    if stage not in stages.BY_KEY:
        raise KeyError("단계를 찾을 수 없습니다.")
    _check_revision(work, req.revision)
    missing = [stages.BY_KEY[parent].label for parent in DEPENDENCIES[stage] if parent not in work["state"]["outputs"]]
    if missing:
        raise Conflict(f"{', '.join(missing)} 단계를 먼저 실행하세요.")


Progress = Callable[[str, int | None, int | None], None]


def run(work_id: str, owner: str, stage: str, req: StepRequest, key: str | None,
        progress: Progress = lambda *_: None) -> dict:
    _work(work_id, owner)
    with db.operation_lock("rag_work", work_id) as acquired:
        if not acquired:
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.")
        work = _work(work_id, owner)
        _check_step(work, stage, req)
        state = work["state"]
        outputs, configs = state["outputs"], state["configs"]
        configs[stage] = (ChunkingSpec.model_validate(req.config).model_dump() if stage == "chunking"
                          else stages.normalize(stage, req.config))
        cfg = pipeline_config(PipelineConfig.model_validate(state["base"]), configs)
        if stage == "chunking":
            configs[stage] = cfg.chunking.model_dump()
        attempt_id = new_id("step")
        tracer = Tracer(stage_type="offline" if stage in stages.OFFLINE else "online")

        def read(parent: str) -> dict:
            return _output(outputs[parent], payload=True)["payload"]

        execution = StepExecution(cfg, configs, work, read, tracer, key, attempt_id, progress)
        with tracer.stage("workbench_step", input={"work_id": work_id, "stage": stage}, config=configs[stage]) as trace:
            summary, payload = execution.run(stage)
            trace.summary = {"stage": stage}
        outputs[stage] = attempt_id
        invalidated = _invalidate(outputs, stage)
        work["updated_at"] = _now()
        with db.transaction() as conn:
            conn.execute("INSERT INTO rag_work_outputs VALUES (?, ?, ?, ?, ?)",
                         (attempt_id, db.dumps(configs[stage]), db.dumps(summary),
                          db.dumps(DictPayload.dump_python(payload, mode="json")), tracer.trace_id))
            conn.execute("UPDATE rag_work SET revision=revision+1, state=?, updated_at=? WHERE work_id=?",
                         (db.dumps(state), work["updated_at"], work_id))
        return {"work": _overview({**work, "revision": work["revision"] + 1}), "invalidated": invalidated}


def latest_job(work_id: str) -> dict | None:
    row = db.get_conn().execute(
        "SELECT * FROM rag_work_jobs WHERE work_id=? ORDER BY created_at DESC LIMIT 1", (work_id,)).fetchone()
    job = db.row_to_dict(row, ("progress", "invalidated"))
    if not job:
        return None
    status = job["status"]
    expired = status == "queued" and (utcnow() - datetime.fromisoformat(job["created_at"])).total_seconds() > 120
    if status == "running" or expired:
        with db.operation_lock("rag_work_jobs", job["job_id"]) as acquired:
            if acquired:
                error = "서버에서 실행이 중단되었습니다. 이 단계를 다시 실행하세요."
                changed = db.get_conn().execute(
                    "UPDATE rag_work_jobs SET status='failed', error=?, updated_at=? WHERE job_id=? AND status=?",
                    (error, _now(), job["job_id"], status)).rowcount
                if changed:
                    job.update(status="failed", error=error)
    return job


def start_job(work_id: str, owner: str, stage: str, req: StepRequest) -> dict:
    _check_step(_work(work_id, owner), stage, req)
    latest_job(work_id)
    job_id, now = new_id("workjob"), _now()
    progress = {"message": "실행 대기 중"}
    with db.transaction() as conn:
        _check_step(_work(work_id, owner), stage, req)
        try:
            conn.execute(
                "INSERT INTO rag_work_jobs (job_id, work_id, stage, status, progress, created_at, updated_at) "
                "VALUES (?, ?, ?, 'queued', ?, ?, ?)", (job_id, work_id, stage, db.dumps(progress), now, now))
        except sqlite3.IntegrityError as exc:
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.") from exc
    return {"job_id": job_id, "stage": stage, "status": "queued", "progress": progress}


def run_job(job_id: str, work_id: str, owner: str, stage: str, req: StepRequest, key: str | None) -> None:
    def update(message: str, completed: int | None, total: int | None) -> None:
        progress = {"message": message, "completed": completed, "total": total}
        db.get_conn().execute("UPDATE rag_work_jobs SET progress=?, updated_at=? WHERE job_id=?",
                              (db.dumps(progress), _now(), job_id))

    with db.operation_lock("rag_work_jobs", job_id) as acquired:
        if not acquired:
            return
        conn = db.get_conn()
        claimed = conn.execute(
            "UPDATE rag_work_jobs SET status='running', updated_at=? WHERE job_id=? AND status='queued'",
            (_now(), job_id)).rowcount
        if not claimed:
            return
        try:
            update(f"{stages.BY_KEY[stage].label} 실행 중", None, None)
            result = run(work_id, owner, stage, req, key, update)
        except Exception as exc:
            message = str(exc).replace(key, "***") if key else str(exc)
            conn.execute("UPDATE rag_work_jobs SET status='failed', error=?, updated_at=? WHERE job_id=?",
                         (message or "실행에 실패했습니다.", _now(), job_id))
        else:
            conn.execute(
                "UPDATE rag_work_jobs SET status='done', progress=?, invalidated=?, updated_at=? WHERE job_id=?",
                (db.dumps({"message": "실행 완료", "completed": 1, "total": 1}),
                 db.dumps(result["invalidated"]), _now(), job_id))
