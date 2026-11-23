"""단계 실행 (결과를 저장한다)과 저장하지 않는 테스트 실행."""
from __future__ import annotations

from sqlalchemy import update
from app.storage.models import RagWork, WorkOutput

import time
from collections.abc import Callable

from app.cancellation import checkpoint, deadline_scope
from app.config import PipelineConfig
from sqlalchemy.exc import NoResultFound
from app.errors import Conflict
from app.experiments.workbench.records import (
    QuestionText,
    StageConfigRequest,
    check_revision,
    get_record,
    invalidate,
    overview,
    read_output,
    require_stage,
    run_inputs,
)
from app.experiments.workbench.results import latest_generation
from app.observability.tracer import Tracer, new_id
from app.pipeline import stages
from app.pipeline.work_steps import StepExecution, pipeline_config
from app.schemas.models import ContextRecord, utcnow
from app.storage import db
from app.workers import queue

Progress = Callable[[str, int | None, int | None], None]


class StepRequest(StageConfigRequest):
    question: QuestionText | None = None


class StagePreviewRequest(StageConfigRequest):
    question: QuestionText | None = None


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
        raise NoResultFound("미리보기 단계를 찾을 수 없습니다.")
    work = get_record(work_id, owner)
    check_revision(work, req.revision)
    state = work["state"]
    configs = {**state["configs"], stage: stages.normalize(stage, req.config)}
    cfg = pipeline_config(PipelineConfig.model_validate(state["base"]), configs)
    if stage == "validation" and req.question is None:
        answer = latest_generation(work_id)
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


def check_step(work: dict, stage: str, req: StepRequest) -> None:
    require_stage(stage)
    check_revision(work, req.revision)
    if req.question is not None and stage != "generation":
        raise ValueError("답변 생성 단계에서 질문을 입력하세요.")
    if stage in stages.ONLINE and not (req.question or work["question"]):
        raise ValueError("질문을 입력하세요.")
    outputs = work["state"]["outputs"]
    missing = [stages.BY_KEY[parent].label for parent in run_inputs(stage) if parent not in outputs]
    if missing:
        raise Conflict(f"{', '.join(missing)} 단계를 먼저 실행하세요.")


def run(work_id: str, owner: str, stage: str, req: StepRequest, key: str | None,
        progress: Progress = lambda *_: None, *, job_id: str | None = None) -> dict:
    """단계를 실행한다. 답변 생성은 저장된 색인과 현재 설정으로 질문 처리부터 인용 검증까지 실행한다.
    job_id 가 있으면 결과 저장과 같은 트랜잭션에서 그 작업을 done 으로 바꾼다 (중간에 죽어도 둘이 어긋나지 않게)."""
    checkpoint()
    get_record(work_id, owner)
    with db.operation_lock("rag_work", work_id) as acquired:
        if not acquired:
            raise Conflict("이 작업에서 다른 단계가 실행 중입니다.")
        work = get_record(work_id, owner)
        check_step(work, stage, req)
        state = work["state"]
        outputs, configs = state["outputs"], state["configs"]
        configs[stage] = stages.normalize(stage, req.config)
        cfg = pipeline_config(PipelineConfig.model_validate(state["base"]), configs)
        invalidated = invalidate(outputs, stage)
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
                started_at = utcnow().isoformat()
                summary, payload = execution.run(step)
                checkpoint()
                attempts.append(WorkOutput(attempt_id=attempt_id, config=configs[step], summary=summary, payload=payload,
                    trace_id=tracer.trace_id, inputs=dict(outputs), work_id=work_id, stage=step,
                    started_at=started_at, completed_at=utcnow().isoformat()))
                outputs[step] = attempt_id
                payloads[step] = payload
            trace.summary = {"stage": stage, "steps": list(steps)}
        work["updated_at"] = utcnow().isoformat()
        with db.transaction() as session:
            checkpoint()
            session.add_all(attempts)
            session.execute(update(RagWork).where(RagWork.work_id == work_id).values(
                revision=RagWork.revision + 1, question=work["question"], state=state,
                comparison=work["comparison"], updated_at=work["updated_at"]))
            if job_id is not None:
                queue.finish(job_id, invalidated=invalidated, progress=queue.progress_value("실행 완료", 1, 1), session=session)
        return {"work": overview({**work, "revision": work["revision"] + 1}), "invalidated": invalidated}
