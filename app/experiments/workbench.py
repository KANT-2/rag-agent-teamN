"""A saved hands-on RAG work session and its immutable stage outputs."""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.cancellation import (
    JobCancelled,
    cancellation_scope,
    checkpoint,
    deadline_scope,
)
from app.config import PipelineConfig, baseline_config
from app.errors import Conflict
from app.observability.tracer import Tracer, new_id
from app.pipeline import stages
from app.pipeline.index_store import vector_preview
from app.pipeline.offline import dataset_version, list_pdfs
from app.pipeline.work_steps import StepExecution, output_documents, pipeline_config, source_pdf, work_source_files
from app.schemas.models import ContextRecord, utcnow
from app.storage import credentials, db
from app.storage.artifacts import read_jsonl_row

JOB_STATUS_COLUMNS = "job_id, work_id, stage, status, cancel_requested, progress, error, invalidated, created_at, updated_at"
QuestionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


class WorkRequest(BaseModel):
    source_file: str | None = None
    source_files: list[str] | None = None
    question: QuestionText | None = None
    name: Title = ""


class StageConfigRequest(BaseModel):
    revision: int = Field(ge=0)
    config: dict


class StepRequest(StageConfigRequest):
    question: QuestionText | None = None


class StagePreviewRequest(StageConfigRequest):
    question: QuestionText | None = None


class ComparisonRequest(BaseModel):
    revision: int = Field(ge=0)
    name: Title = ""


def _now() -> str:
    return utcnow().isoformat()


def catalog() -> dict:
    base = baseline_config()
    return {"workflow": stages.templates(base), "config": base.model_dump(),
            "documents": [path.name for path in list_pdfs()]}


def _references(owner: str) -> list[dict]:
    return db.query("SELECT * FROM rag_work WHERE owner=? ORDER BY updated_at DESC LIMIT 100",
                    (owner,), json_cols=("state", "comparison"))


def get_record(work_id: str, owner: str) -> dict:
    row = db.get_conn().execute("SELECT * FROM rag_work WHERE work_id=? AND owner=?", (work_id, owner)).fetchone()
    record = db.row_to_dict(row, ("state", "comparison"))
    if record is None:
        raise KeyError("작업을 찾을 수 없습니다.")
    return record


def read_output(attempt_id: str, *, payload: bool = False) -> dict:
    columns = "*" if payload else "attempt_id, config, summary, trace_id"
    row = db.get_conn().execute(f"SELECT {columns} FROM rag_work_outputs WHERE attempt_id=?", (attempt_id,)).fetchone()
    return db.row_to_dict(row, ("config", "summary", "payload", "inputs"))


def _overview(work: dict) -> dict:
    outputs = work["state"]["outputs"]
    result = {key: work[key] for key in ("work_id", "name", "source_file", "question", "updated_at", "revision")}
    result.update(
        source_files=work_source_files(work),
        completed=list(outputs),
        configured=work["state"].get("configured", []),
        ready=[s.key for s in stages.WORKFLOW if all(dep in outputs for dep in _run_inputs(s.key))],
        next_stage=next((key for key in stages.BY_KEY if key not in outputs), None),
        comparison={key: work["comparison"][key] for key in ("name", "work_id")} if work["comparison"] else None,
        job=latest_job(work["work_id"]),
    )
    return result


def list_work(owner: str) -> list[dict]:
    return [_overview(work) for work in _references(owner)]


def get_work(work_id: str, owner: str) -> dict:
    return _overview(get_record(work_id, owner))


def get_work_pdf(work_id: str, owner: str, filename: str | None = None) -> Path:
    return source_pdf(get_record(work_id, owner), filename)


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
    names = req.source_files if req.source_files is not None else [req.source_file] if req.source_file else []
    filenames = list(dict.fromkeys(names))
    if not filenames:
        raise ValueError("PDF를 한 개 이상 선택하세요.")
    available = {path.name: path for path in list_pdfs()}
    pdfs = []
    for name in filenames:
        if name not in available:
            raise KeyError("선택한 PDF를 찾을 수 없습니다.")
        pdfs.append(available[name])
    base = baseline_config()
    state = {"configs": {item["key"]: item["config"] for item in stages.templates(base)},
             "outputs": {}, "base": base.model_dump(), "source_files": filenames}
    question = req.question or ""
    default_name = filenames[0] if len(filenames) == 1 else f"{filenames[0]} 외 {len(filenames) - 1}개"
    return _insert(owner, req.name or question[:100] or default_name, filenames[0], dataset_version(pdfs), question, state)


def check_revision(work: dict, revision: int) -> None:
    if work["revision"] != revision:
        raise Conflict("다른 탭에서 작업이 바뀌었습니다. 새로고침 후 다시 실행하세요.")


def compare(work_id: str, owner: str, req: ComparisonRequest) -> dict:
    work = get_record(work_id, owner)
    check_revision(work, req.revision)
    if not work["state"]["outputs"]:
        raise ValueError("한 단계 이상 실행한 뒤 비교 작업을 만드세요.")
    baseline = {"work_id": work_id, "name": work["name"], "question": work["question"], "outputs": work["state"]["outputs"],
                "revision": work["revision"]}
    return _insert(owner, req.name or f"{work['name'][:110]} · 비교 B", work["source_file"],
                   work["source_version"], work["question"], work["state"], baseline)


def _pdf_result(stage: str, record: dict, payload: dict, outputs: dict, page: int | None,
                filename: str | None) -> tuple[dict, list]:
    parsed = payload if stage == "parse" else read_output(outputs["parse"], payload=True)["payload"]
    documents = output_documents(parsed)
    filename = filename or documents[0]["source_file"]
    document = next((doc for doc in documents if doc["source_file"] == filename), None)
    if document is None:
        raise KeyError("실행 결과에서 PDF를 찾을 수 없습니다.")
    page_count = document["page_count"]
    chunks = [row for row in payload["rows"] if row["source_file"] == filename] if stage == "chunking" else []
    if page is None:
        page = min((number for row in chunks for number in row["pdf_pages"]), default=1)
    page = min(page, max(1, page_count))
    doc_pages = (row for row in parsed["rows"] if row["source_file"] == filename)
    position, source = next(((i, row) for i, row in enumerate(doc_pages) if row["pdf_page"] == page), (None, {}))
    pdf = {"filename": filename, "page": page, "page_count": page_count, "printed_page": source.get("printed_page"),
           "section_title": source.get("section_title"), "text": source.get("text")}
    if stage == "parse":
        summary = record["summary"]
        artifact = summary.get("documents", {}).get(filename, {}).get("artifact") or summary.get("artifact")
        if artifact and position is not None:
            pdf.update(artifact=artifact, artifact_row=position + 1)
            try:
                saved = read_jsonl_row(artifact, position)
            except FileNotFoundError:
                saved = None
            if saved is not None and saved.get("pdf_page") == page:
                source = {**source, **saved}
        return pdf, [source] if source else []

    chunked = next(doc for doc in output_documents(payload) if doc["source_file"] == filename)
    by_page = {int(number): start for number, start in chunked.get("page_starts", payload.get("page_starts", {})).items()}
    start = by_page.get(page)
    text = chunked["text"]
    end = min((offset for number, offset in by_page.items() if number > page), default=len(text))
    if start is not None:
        pdf.update(source_text=pdf["text"], text=text[start:end], page_start=start, page_end=end)
    return pdf, [row for row in chunks if page in row["pdf_pages"]]


def result_page(record: dict | None, stage: str, outputs: dict, offset: int, limit: int, *,
                preview: bool, pdf_page: int | None, filename: str | None = None) -> dict | None:
    """저장된 단계 결과 한 쪽(offset..offset+limit). preview 면 화면용 자료(PDF 쪽·벡터 미리보기 등)를 붙인다.
    outputs: 이 결과를 만들 때 쓴 앞 단계 결과 ID (단계 → attempt_id)."""
    if record is None:
        return None
    payload = record.pop("payload")
    record.pop("inputs", None)
    rows = payload.get("rows", [])
    if preview and stage in ("parse", "chunking"):
        record["pdf"], rows = _pdf_result(stage, record, payload, outputs, pdf_page, filename)
    elif preview and stage == "embed":
        return {**record, **vector_preview(payload["index_version"], offset, limit)}
    elif preview and stage == "query":
        record["query"] = payload["query"]
    elif preview and stage == "generation":
        record["question"] = read_output(outputs["query"], payload=True)["payload"]["query"]["raw_question"]
    elif preview and stage == "context":
        record["excluded"] = payload.get("excluded", [])
    elif preview and stage == "validation" and rows:
        context = read_output(outputs["context"], payload=True)["payload"]["rows"]
        by_chunk = {item["chunk_id"]: item for item in context}
        rows = [{**by_chunk.get(row["chunk_id"], {}), **row} for row in rows]
    if preview and stage in ("dense", "bm25", "fusion", "rerank", "context"):
        record["index_version"] = read_output(outputs["embed"])["summary"]["index_version"]
    return {**record, "rows": rows[offset:offset + limit], "total": len(rows)}


def stage_config(work_id: str, owner: str, stage: str) -> dict:
    if stage not in stages.BY_KEY:
        raise KeyError("단계를 찾을 수 없습니다.")
    work = get_record(work_id, owner)
    return {"revision": work["revision"], "config": work["state"]["configs"][stage]}


def _latest_generation(work_id: str) -> dict | None:
    row = db.get_conn().execute(
        "SELECT * FROM rag_work_outputs WHERE work_id=? AND stage='generation' "
        "AND LENGTH(TRIM(COALESCE(json_extract(summary,'$.answer'),''))) > 0 "
        "ORDER BY completed_at DESC, attempt_id DESC LIMIT 1", (work_id,)).fetchone()
    return db.row_to_dict(row, ("config", "summary", "payload", "inputs"))


def last_answer_stage(work_id: str, owner: str, stage: str) -> dict:
    get_record(work_id, owner)
    if stage not in stages.ONLINE:
        raise KeyError("답변 실행에서 이 단계를 찾을 수 없습니다.")
    answer = _latest_generation(work_id)
    if answer is None:
        return {"result": None}
    if stage == "generation":
        record = answer
    elif stage == "validation":
        row = db.get_conn().execute(
            "SELECT * FROM rag_work_outputs WHERE work_id=? AND stage='validation' "
            "AND json_extract(inputs,'$.generation')=? ORDER BY completed_at DESC LIMIT 1",
            (work_id, answer["attempt_id"])).fetchone()
        record = db.row_to_dict(row, ("config", "summary", "payload", "inputs"))
    else:
        attempt = answer["inputs"].get(stage)
        record = read_output(attempt, payload=True) if attempt else None
    return {"result": result_page(record, stage, answer["inputs"], 0, 20, preview=True, pdf_page=None)}


def detail(work_id: str, owner: str, stage: str, offset: int, limit: int,
           preview: bool = False, pdf_page: int | None = None, filename: str | None = None) -> dict:
    if stage not in stages.BY_KEY:
        raise KeyError("단계를 찾을 수 없습니다.")
    work = get_record(work_id, owner)
    state = work["state"]
    outputs = state["outputs"]
    baseline = work["comparison"]["outputs"] if work["comparison"] else {}
    current_id, baseline_id = outputs.get(stage), baseline.get(stage)
    current = read_output(current_id, payload=True) if current_id else None
    empty_answer = stage == "generation" and current is not None and not (current["summary"].get("answer") or "").strip()
    if stage == "generation" and (current is None or empty_answer):
        current = _latest_generation(work_id) or current
    result_outputs = current["inputs"] if current and stage == "generation" else outputs
    frozen = read_output(baseline_id, payload=True) if baseline_id and baseline_id != current_id else None
    if preview and stage == "chunking" and pdf_page is None and (current or frozen):
        chosen = filename or work_source_files(work)[0]
        pdf_page = min((number for row in (current or frozen)["payload"]["rows"]
                        if row["source_file"] == chosen for number in row["pdf_pages"]), default=1)
    return {
        "stage": stage, "revision": work["revision"], "config": state["configs"][stage],
        "invalidates": _invalidate(dict(outputs), stage),
        "inputs": [{"stage": parent, "summary": read_output(outputs[parent])["summary"] if parent in outputs else None}
                   for parent in _run_inputs(stage)],
        "result": result_page(current, stage, result_outputs, offset, limit, preview=preview, pdf_page=pdf_page,
                              filename=filename),
        "previous_answer": stage == "generation" and current is not None and current["attempt_id"] != current_id,
        "empty_answer": empty_answer,
        "baseline": result_page(frozen, stage, baseline, offset, limit, preview=preview, pdf_page=pdf_page,
                                filename=filename),
        "matches_baseline": baseline_id is not None and baseline_id == current_id,
    }


def _invalidate(outputs: dict, stage: str) -> list[str]:
    """stage 를 다시 실행하면 쓸 수 없게 되는 뒤 단계 결과를 outputs 에서 지우고 그 목록을 돌려준다."""
    invalidated = [key for key in stages.downstream(stage) if key in outputs]
    for key in invalidated:
        del outputs[key]
    return invalidated


def apply_stage_config(work_id: str, owner: str, stage: str, req: StageConfigRequest) -> dict:
    get_record(work_id, owner)
    if stage not in stages.BY_KEY:
        raise KeyError("단계를 찾을 수 없습니다.")
    config = stages.normalize(stage, req.config)
    with db.operation_lock("rag_work", work_id) as acquired:
        if not acquired:
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.")
        with db.transaction() as conn:
            work = get_record(work_id, owner)
            check_revision(work, req.revision)
            if conn.execute("SELECT 1 FROM rag_work_jobs WHERE work_id=? AND status IN ('queued','running')",
                            (work_id,)).fetchone():
                raise Conflict("실행 중인 작업의 설정은 변경할 수 없습니다.")
            state = work["state"]
            changed = state["configs"][stage] != config
            configured = state.setdefault("configured", [])
            if changed:
                state["configs"][stage] = config
                state["outputs"].pop(stage, None)
                _invalidate(state["outputs"], stage)
            if changed or stage not in configured:
                state["configured"] = list(dict.fromkeys([*configured, stage]))
                work["updated_at"] = _now()
                work["revision"] += 1
                conn.execute("UPDATE rag_work SET revision=?, state=?, updated_at=? WHERE work_id=?",
                             (work["revision"], db.dumps(state), work["updated_at"], work_id))
    return _overview(work)


def _run_inputs(stage: str) -> tuple[str, ...]:
    return ("embed",) if stage == "generation" else stages.BY_KEY[stage].after


def _online_steps(stage: str, configs: dict) -> tuple[str, ...]:
    required = {stage}
    for step in reversed(stages.ONLINE):
        if step in required:
            if step in ("dense", "bm25") and configs[step]["step"] is None:
                continue
            required.update(stages.BY_KEY[step].after)
    return tuple(step for step in stages.ONLINE if step in required)


def preview_stage(work_id: str, owner: str, stage: str, req: StagePreviewRequest, key: str | None) -> dict:
    if stage not in stages.ONLINE or stage == "generation":
        raise KeyError("미리보기 단계를 찾을 수 없습니다.")
    work = get_record(work_id, owner)
    check_revision(work, req.revision)
    state = work["state"]
    configs = {**state["configs"], stage: stages.normalize(stage, req.config)}
    cfg = pipeline_config(PipelineConfig.model_validate(state["base"]), configs)
    if stage == "validation" and req.question is None:
        answer = _latest_generation(work_id)
        if answer is None:
            raise Conflict("먼저 답변을 생성하거나 테스트 질문을 입력하세요.")
        inputs = answer["inputs"]
        payloads = {step: read_output(inputs[step], payload=True)["payload"] for step in ("embed", "query", "context", "prompt")}
        payloads["generation"] = answer["payload"]
        work["question"] = payloads["query"]["query"]["raw_question"]
        steps = ("validation",)
    else:
        if req.question is None:
            raise ValueError("테스트 질문을 입력하세요.")
        embed_attempt = state["outputs"].get("embed")
        if not embed_attempt:
            raise Conflict("문서 임베딩·색인을 먼저 실행하세요.")
        work["question"] = req.question
        payloads = {"embed": read_output(embed_attempt, payload=True)["payload"]}
        steps = _online_steps(stage, configs)
    execution = StepExecution(cfg, configs, work, payloads.__getitem__, Tracer(record=False), key, "", lambda *_: None)
    with deadline_scope(time.monotonic() + 50):
        for step in steps:
            checkpoint()
            summary, payloads[step] = execution.run(step)
        checkpoint()
    payload = payloads[stage]
    rows = payload.get("rows", [])
    if stage == "validation":
        records = [ContextRecord.model_validate(row) for row in payloads["context"]["rows"]]
        context = {row.chunk_id: row.model_dump() for row in records}
        rows = [{**context.get(row.chunk_id, {}), **row.model_dump()} for row in rows]
    return {
        "config": configs[stage], "summary": summary, "rows": rows[:20], "total": len(rows),
        "query": payloads.get("query", {}).get("query"), "question": work["question"],
        "excluded": payload.get("excluded", [])[:20], "index_version": payloads["embed"]["index_version"],
    }


def _check_step(work: dict, stage: str, req: StepRequest) -> None:
    if stage not in stages.BY_KEY:
        raise KeyError("단계를 찾을 수 없습니다.")
    check_revision(work, req.revision)
    if req.question is not None and stage != "generation":
        raise ValueError("답변 생성 단계에서 질문을 입력하세요.")
    if stage in stages.ONLINE and not (req.question or work["question"]):
        raise ValueError("질문을 입력하세요.")
    outputs = work["state"]["outputs"]
    missing = [stages.BY_KEY[parent].label for parent in _run_inputs(stage) if parent not in outputs]
    if missing:
        raise Conflict(f"{', '.join(missing)} 단계를 먼저 실행하세요.")


Progress = Callable[[str, int | None, int | None], None]


def run(work_id: str, owner: str, stage: str, req: StepRequest, key: str | None,
        progress: Progress = lambda *_: None, *, job_id: str | None = None) -> dict:
    """단계를 실행한다. 답변 생성은 저장된 색인과 현재 설정으로 질문 처리부터 인용 검증까지 실행한다.
    job_id 가 있으면 결과 저장과 같은 트랜잭션에서 그 실행 기록을 done 으로 바꾼다 (중간에 죽어도 둘이 어긋나지 않게)."""
    checkpoint()
    get_record(work_id, owner)
    with db.operation_lock("rag_work", work_id) as acquired:
        if not acquired:
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.")
        work = get_record(work_id, owner)
        _check_step(work, stage, req)
        state = work["state"]
        outputs, configs = state["outputs"], state["configs"]
        configs[stage] = stages.normalize(stage, req.config)
        cfg = pipeline_config(PipelineConfig.model_validate(state["base"]), configs)
        invalidated = _invalidate(outputs, stage)
        steps = _online_steps("validation", configs) if stage == "generation" else (stage,)
        invalidated = [step for step in invalidated if step not in steps]
        if req.question is not None and req.question != work["question"]:
            if work["comparison"] is not None:
                work["comparison"].setdefault("question", work["question"])
            work["question"] = req.question
        for step in stages.ONLINE if stage == "generation" else steps:
            outputs.pop(step, None)

        payloads = {}
        attempts = []

        def read(parent: str) -> dict:
            if parent in payloads:
                return payloads[parent]
            return read_output(outputs[parent], payload=True)["payload"]

        tracer = Tracer(stage_type="offline" if stage in stages.OFFLINE else "online", work_id=work_id)
        trace_input = {"work_id": work_id, "stage": stage}
        if stage in stages.ONLINE:
            trace_input["question"] = work["question"]
        trace_name = "rag_pipeline" if stage == "generation" else "workbench_step"
        with tracer.stage(trace_name, input=trace_input, config=configs[stage]) as trace:
            for i, step in enumerate(steps):
                if len(steps) > 1:
                    progress(f"{stages.BY_KEY[step].label} 실행 중", i, len(steps))
                attempt_id = new_id("step")
                execution = StepExecution(cfg, configs, work, read, tracer, key, attempt_id, progress)
                started_at = _now()
                summary, payload = execution.run(step)
                checkpoint()
                attempts.append((attempt_id, db.dumps(configs[step]), db.dumps(summary), db.dumps(payload),
                                 tracer.trace_id, db.dumps(outputs), work_id, step, started_at, _now()))
                outputs[step] = attempt_id
                payloads[step] = payload
            trace.summary = {"stage": stage, "steps": list(steps)}
        work["updated_at"] = _now()
        with db.transaction() as conn:
            checkpoint()
            conn.executemany("INSERT INTO rag_work_outputs (attempt_id, config, summary, payload, trace_id, inputs, "
                             "work_id, stage, started_at, completed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", attempts)
            conn.execute("UPDATE rag_work SET revision=revision+1, question=?, state=?, comparison=?, updated_at=? "
                         "WHERE work_id=?",
                         (work["question"], db.dumps(state), db.dumps(work["comparison"]) if work["comparison"] else None,
                          work["updated_at"], work_id))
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
    _check_step(get_record(work_id, owner), stage, req)
    credential = credentials.seal(key)
    job_id, now = new_id("workjob"), _now()
    progress = {"message": "실행 대기 중"}
    with db.transaction() as conn:
        _check_step(get_record(work_id, owner), stage, req)
        try:
            conn.execute(
                "INSERT INTO rag_work_jobs (job_id, work_id, stage, status, progress, created_at, updated_at, request, credential) "
                "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)",
                (job_id, work_id, stage, db.dumps(progress), now, now, req.model_dump_json(), credential))
        except sqlite3.IntegrityError as exc:
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.") from exc
    return {"job_id": job_id, "stage": stage, "status": "queued", "progress": progress}


def cancel_job(work_id: str, owner: str, job_id: str) -> dict:
    get_record(work_id, owner)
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
    """대기 중인 단계 실행 하나를 맡아 실행한다 (워커가 부른다). 다른 프로세스가 맡았으면 False.
    성공하면 run() 이 결과와 함께 작업 상태를 done 으로 바꾸고, 실패·취소는 여기서 기록한다."""
    conn = db.get_conn()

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
        except Exception as exc:  # noqa: BLE001 - any step failure must update the job state
            message = str(exc).replace(key, "***") if key else str(exc)
            conn.execute(
                "UPDATE rag_work_jobs SET status=CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END, "
                "error=CASE WHEN cancel_requested THEN NULL ELSE ? END, credential=NULL, updated_at=? "
                "WHERE job_id=? AND status='running'", (message or "실행에 실패했습니다.", _now(), job_id))
        return True
