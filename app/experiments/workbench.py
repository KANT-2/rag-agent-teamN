"""A saved hands-on RAG work session and its immutable stage outputs."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Annotated, Callable

from pydantic import BaseModel, Field, StringConstraints, TypeAdapter

from app.cancellation import JobCancelled, cancellation_scope, checkpoint
from app.config import ChunkingSpec, PipelineConfig
from app.core.chunking.stream import build_stream
from app.experiments import setup, stages
from app.observability.tracer import Tracer, new_id
from app.pipeline.index_store import vector_preview
from app.pipeline.offline import dataset_version, list_pdfs
from app.pipeline.work_steps import DEPENDENCIES, StepExecution, pipeline_config, source_pdf
from app.schemas.models import Document, DocumentPage, utcnow
from app.storage import db
from app.storage.artifacts import read_jsonl_row, work_artifacts
from app.workers import credentials

DictPayload = TypeAdapter(dict)
JOB_STATUS_COLUMNS = "job_id, work_id, stage, status, cancel_requested, progress, error, invalidated, created_at, updated_at"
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
    return db.row_to_dict(row, ("config", "summary", "payload", "inputs"))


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


def get_work_pdf(work_id: str, owner: str) -> Path:
    return source_pdf(_work(work_id, owner))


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
    if not work["state"]["outputs"]:
        raise ValueError("한 단계 이상 실행한 뒤 비교 작업을 만드세요.")
    baseline = {"work_id": work_id, "name": work["name"], "outputs": work["state"]["outputs"],
                "revision": work["revision"]}
    return _insert(owner, req.name or f"{work['name'][:110]} · 비교 B", work["source_file"],
                   work["source_version"], work["question"], work["state"], baseline)


def _pdf_result(stage: str, record: dict, payload: dict, outputs: dict, page: int) -> tuple[dict, list]:
    parsed = payload if stage == "parse" else _output(outputs["parse"], payload=True)["payload"]
    page_count = parsed["document"]["page_count"]
    page = min(page, max(1, page_count))
    position, source = next(((i, row) for i, row in enumerate(parsed["rows"]) if row["pdf_page"] == page), (None, {}))
    pdf = {"page": page, "page_count": page_count, "printed_page": source.get("printed_page"),
           "section_title": source.get("section_title"), "text": source.get("text")}
    if stage == "parse":
        artifact = record["summary"].get("artifact")
        if artifact and position is not None:
            pdf["artifact_row"] = position + 1
            try:
                saved = read_jsonl_row(artifact, position)
            except FileNotFoundError:
                saved = None
            if saved is not None and saved.get("pdf_page") == page:
                source = {**source, **saved}
        return pdf, [source] if source else []

    starts = payload.get("page_starts")
    if starts is None:  # Early workspace runs saved the text and chunks but not the offsets.
        doc = Document.model_validate(parsed["document"])
        pages = [DocumentPage.model_validate(row) for row in parsed["rows"]]
        starts = build_stream(doc, pages, skip_front_matter=record["config"]["skip_front_matter"]).page_starts
    by_page = {int(number): start for number, start in starts.items()}
    start = by_page.get(page)
    text = payload["document"]["text"]
    end = min((offset for number, offset in by_page.items() if number > page), default=len(text))
    if start is not None:
        pdf.update(source_text=pdf["text"], text=text[start:end], page_start=start, page_end=end)
    return pdf, [row for row in payload["rows"] if page in row["pdf_pages"]]


def _result_page(record: dict | None, stage: str, outputs: dict, offset: int, limit: int,
                 preview: bool, pdf_page: int | None) -> dict | None:
    if record is None:
        return None
    payload = record.pop("payload")
    record.pop("inputs", None)
    rows = payload.get("rows", [])
    if preview and stage in ("parse", "chunking"):
        record["pdf"], rows = _pdf_result(stage, record, payload, outputs, pdf_page or 1)
    elif preview and stage == "embed":
        return {**record, **vector_preview(payload["index_version"], offset, limit)}
    elif preview and stage == "query":
        record["query"] = payload["query"]
    elif preview and stage == "context":
        record["excluded"] = payload.get("excluded", [])
    elif preview and stage == "validation" and rows:
        context = _output(outputs["context"], payload=True)["payload"]["rows"]
        by_chunk = {item["chunk_id"]: item for item in context}
        rows = [{**by_chunk.get(row["chunk_id"], {}), **row} for row in rows]
    if preview and stage in ("dense", "bm25", "fusion", "rerank", "context"):
        record["index_version"] = _output(outputs["embed"])["summary"]["index_version"]
    return {**record, "rows": rows[offset:offset + limit], "total": len(rows)}


def detail(work_id: str, owner: str, stage: str, offset: int, limit: int,
           preview: bool = False, pdf_page: int | None = None) -> dict:
    if stage not in stages.BY_KEY:
        raise KeyError("단계를 찾을 수 없습니다.")
    work = _work(work_id, owner)
    state = work["state"]
    outputs = state["outputs"]
    baseline = work["comparison"]["outputs"] if work["comparison"] else {}
    current_id, baseline_id = outputs.get(stage), baseline.get(stage)
    current = _output(current_id, payload=True) if current_id else None
    frozen = _output(baseline_id, payload=True) if baseline_id and baseline_id != current_id else None
    if preview and stage == "chunking" and pdf_page is None:
        primary = current or frozen
        if primary is not None:
            pdf_page = min((page for row in primary["payload"]["rows"] for page in row["pdf_pages"]), default=1)
    return {
        "stage": stage, "revision": work["revision"], "config": state["configs"][stage],
        "invalidates": _invalidate(dict(outputs), stage),
        "inputs": [{"stage": parent, "summary": _output(outputs[parent])["summary"] if parent in outputs else None}
                   for parent in DEPENDENCIES[stage]],
        "result": _result_page(current, stage, outputs, offset, limit, preview, pdf_page),
        "baseline": _result_page(frozen, stage, baseline, offset, limit, preview, pdf_page),
        "matches_baseline": baseline_id is not None and baseline_id == current_id,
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
        progress: Progress = lambda *_: None, *, job_id: str | None = None) -> dict:
    checkpoint()
    _work(work_id, owner)
    with work_artifacts(work_id), db.operation_lock("rag_work", work_id) as acquired:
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
        tracer = Tracer(stage_type="offline" if stage in stages.OFFLINE else "online", work_id=work_id)

        def read(parent: str) -> dict:
            return _output(outputs[parent], payload=True)["payload"]

        execution = StepExecution(cfg, configs, work, read, tracer, key, attempt_id, progress)
        started_at = _now()
        with tracer.stage("workbench_step", input={"work_id": work_id, "stage": stage}, config=configs[stage]) as trace:
            summary, payload = execution.run(stage)
            checkpoint()
            trace.summary = {"stage": stage}
        source_attempts = db.dumps({key: value for key, value in outputs.items() if key != stage})
        outputs[stage] = attempt_id
        invalidated = _invalidate(outputs, stage)
        work["updated_at"] = _now()
        result = db.dumps(DictPayload.dump_python(payload, mode="json"))
        with db.transaction() as conn:
            checkpoint()
            conn.execute("INSERT INTO rag_work_outputs (attempt_id, config, summary, payload, trace_id, inputs, work_id, "
                         "stage, started_at, completed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (attempt_id, db.dumps(configs[stage]), db.dumps(summary), result, tracer.trace_id, source_attempts,
                          work_id, stage, started_at, work["updated_at"]))
            conn.execute("UPDATE rag_work SET revision=revision+1, state=?, updated_at=? WHERE work_id=?",
                         (db.dumps(state), work["updated_at"], work_id))
            if job_id is not None:
                conn.execute(
                    "UPDATE rag_work_jobs SET status='done', progress=?, invalidated=?, updated_at=?, credential=NULL WHERE job_id=?",
                    (db.dumps({"message": "실행 완료", "completed": 1, "total": 1}),
                     db.dumps(invalidated), work["updated_at"], job_id))
        return {"work": _overview({**work, "revision": work["revision"] + 1}), "invalidated": invalidated}


def latest_job(work_id: str) -> dict | None:
    row = db.get_conn().execute(
        f"SELECT {JOB_STATUS_COLUMNS} FROM rag_work_jobs WHERE work_id=? ORDER BY created_at DESC LIMIT 1",
        (work_id,)).fetchone()
    return db.row_to_dict(row, ("progress", "invalidated"))


def start_job(work_id: str, owner: str, stage: str, req: StepRequest, key: str | None = None) -> dict:
    _check_step(_work(work_id, owner), stage, req)
    credential = credentials.seal(key)
    job_id, now = new_id("workjob"), _now()
    progress = {"message": "실행 대기 중"}
    with db.transaction() as conn:
        _check_step(_work(work_id, owner), stage, req)
        try:
            conn.execute(
                "INSERT INTO rag_work_jobs (job_id, work_id, stage, status, progress, created_at, updated_at, request, credential) "
                "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)",
                (job_id, work_id, stage, db.dumps(progress), now, now, req.model_dump_json(), credential))
        except sqlite3.IntegrityError as exc:
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.") from exc
    return {"job_id": job_id, "stage": stage, "status": "queued", "progress": progress}


def cancel_job(work_id: str, owner: str, job_id: str) -> dict:
    _work(work_id, owner)
    with db.transaction() as conn:
        conn.execute(
            "UPDATE rag_work_jobs SET cancel_requested=1, "
            "status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END, credential=NULL, updated_at=? "
            "WHERE work_id=? AND job_id=? AND status IN ('queued','running')",
            (_now(), work_id, job_id))
        row = conn.execute(f"SELECT {JOB_STATUS_COLUMNS} FROM rag_work_jobs WHERE work_id=? AND job_id=?",
                           (work_id, job_id)).fetchone()
    if row is None:
        raise KeyError("실행 기록을 찾을 수 없습니다.")
    return db.row_to_dict(row, ("progress", "invalidated"))


def run_job(job_id: str) -> bool:
    def check() -> None:
        if conn.execute("SELECT cancel_requested FROM rag_work_jobs WHERE job_id=?", (job_id,)).fetchone()[0]:
            raise JobCancelled("단계 실행이 취소되었습니다.")

    def update(message: str, completed: int | None, total: int | None) -> None:
        checkpoint()
        progress = {"message": message, "completed": completed, "total": total}
        db.get_conn().execute("UPDATE rag_work_jobs SET progress=?, updated_at=? WHERE job_id=?",
                              (db.dumps(progress), _now(), job_id))

    with db.operation_lock("rag_work_jobs", job_id) as acquired:
        if not acquired:
            return False
        conn = db.get_conn()
        claimed = conn.execute(
            "UPDATE rag_work_jobs SET status='running', updated_at=? WHERE job_id=? AND status IN ('queued', 'running') "
            "RETURNING work_id, stage, request, credential", (_now(), job_id)).fetchone()
        if claimed is None:
            return False
        key = None
        try:
            with cancellation_scope(check):
                checkpoint()
                if claimed["request"] is None:
                    raise ValueError("이전 서버에서 중단된 실행입니다. 이 단계를 다시 실행하세요.")
                row = conn.execute("SELECT owner FROM rag_work WHERE work_id=?", (claimed["work_id"],)).fetchone()
                if row is None:
                    raise KeyError("작업을 찾을 수 없습니다.")
                req = StepRequest.model_validate_json(claimed["request"])
                key = credentials.unseal(claimed["credential"])
                stage = claimed["stage"]
                update(f"{stages.BY_KEY[stage].label} 실행 중", None, None)
                run(claimed["work_id"], row["owner"], stage, req, key, update, job_id=job_id)
        except Exception as exc:
            message = str(exc).replace(key, "***") if key else str(exc)
            conn.execute(
                "UPDATE rag_work_jobs SET status=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END, "
                "error=CASE WHEN cancel_requested THEN NULL ELSE ? END, credential=NULL, updated_at=? "
                "WHERE job_id=? AND status='running'", (message or "실행에 실패했습니다.", _now(), job_id))
        return True
