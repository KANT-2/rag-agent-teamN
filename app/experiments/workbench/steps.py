"""단계 실행 (결과를 저장한다)과 저장하지 않는 테스트 실행."""
from __future__ import annotations

from sqlalchemy import select, update
from app.storage.models import JobCheckpoint, RagWork, WorkOutput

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
from app.experiments.workbench import source_results
from app.experiments.data_versions import VersionRef
from app.observability.tracer import Tracer, new_id
from app.pipeline import stages
from app.pipeline.work_steps import StepExecution, pipeline_config, source_pdfs
from app.pipeline.offline import PreparedChunks, build_index
from app.schemas.models import Chunk
from app.schemas.models import ContextRecord, utcnow
from app.storage import db
from app.workers import queue

Progress = Callable[[str, int | None, int | None], None]


class StepRequest(StageConfigRequest):
    question: QuestionText | None = None
    sources: list[VersionRef] | None = None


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
    if req.sources is not None:
        if stage not in stages.OFFLINE or not req.sources or len(req.sources) > len(work["state"]["source_files"]):
            raise ValueError("PDF 분석·청킹·임베딩 단계에서 PDF마다 저장 결과를 한 개씩 선택하세요.")
        return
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
        if req.sources is not None:
            return _use_sources(work, stage, req, owner, progress, job_id)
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
        saved_steps = ((queue.get(job_id)['execution'] or {}).get('completed_steps') or {}) if job_id else {}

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
                if step in saved_steps:
                    saved = db.scalar(select(JobCheckpoint.output).where(JobCheckpoint.job_id == job_id, JobCheckpoint.stage == step))
                    if saved is None or saved['config'] != configs[step]:
                        raise Conflict('저장된 재개 결과와 현재 단계 설정이 다릅니다.')
                    outputs[step] = saved_steps[step]
                    payloads[step] = saved['payload']
                    attempts.append(WorkOutput(**saved))
                    continue
                attempt_id = new_id("step")
                execution = StepExecution(cfg, configs, work, read, tracer, key, attempt_id, progress)
                started_at = utcnow().isoformat()
                summary, payload = execution.run(step)
                checkpoint()
                output = WorkOutput(attempt_id=attempt_id, config=configs[step], summary=summary, payload=payload,
                    trace_id=tracer.trace_id, inputs=dict(outputs), work_id=work_id, stage=step,
                    started_at=started_at, completed_at=utcnow().isoformat())
                if job_id:
                    with db.transaction() as session:
                        checkpoint()
                        session.add(JobCheckpoint(job_id=job_id, stage=step, output=db.to_dict(output)))
                        saved_steps[step] = attempt_id
                        queue.update_execution(job_id, {'completed_steps': dict(saved_steps), 'external_pending': False,
                                                        'last_stage': step}, session=session)
                attempts.append(output)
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


def _use_sources(work: dict, stage: str, req: StepRequest, owner: str, progress: Progress,
                 job_id: str | None) -> dict:
    progress("데이터 탭의 저장 결과를 읽는 중", 0, 1)
    snapshot = source_results.load(work, stage, req.sources, owner)
    checkpoint()
    state = work["state"]
    outputs = state["outputs"]
    replaced = list(snapshot.configs)
    invalidated = [key for key in stages.downstream("parse") if key in outputs and key not in replaced]
    # 선택 결과의 원래 입력을 복사하므로 기존 결과와 섞이지 않는다. 예전 실행 기록은 보존한다.
    outputs.clear()
    state["configs"].update(snapshot.configs)
    if snapshot.represent is not None:
        state["base"]["indexes"][-1]["represent"] = snapshot.represent
    cfg = pipeline_config(PipelineConfig.model_validate(state["base"]), state["configs"])
    attempts = []
    sources = [ref.model_dump() for ref in req.sources]
    tracer = Tracer(stage_type="offline", work_id=work["work_id"])
    with tracer.stage("workbench_step", input={"work_id": work["work_id"], "stage": stage, "sources": sources},
                      config=snapshot.configs[stage]) as trace:
        for key in replaced:
            checkpoint()
            attempt_id = new_id("step")
            if key == "embed":
                data = snapshot.payloads["chunking"]
                prepared = PreparedChunks(attempt_id, work["source_version"],
                                          [Chunk.model_validate(row).model_copy(update={"vector_row": None})
                                           for row in data["rows"]],
                                          data["documents"], snapshot.vectors, snapshot.model,
                                          parsed=snapshot.payloads["parse"])
                index = build_index(cfg, owner, source_pdfs(work),
                                    progress=lambda message: progress(message, None, None),
                                    prepared=prepared, work_id=work["work_id"])
                summary = {"index_version": index.index_version, "chunks": index.chunk_count,
                           "vector_dimension": index.embedding_dim, "reused_vectors": True}
                payload = {"index_version": index.index_version, "index_trace_id": index.trace_id}
            else:
                payload = snapshot.payloads[key]
                summary = source_results.summary(key, payload)
            summary["sources"] = sources
            now = utcnow().isoformat()
            attempts.append(WorkOutput(attempt_id=attempt_id, work_id=work["work_id"], stage=key,
                                       config=state["configs"][key], summary=summary, payload=payload,
                                       trace_id=tracer.trace_id, inputs=dict(outputs), started_at=now, completed_at=now))
            outputs[key] = attempt_id
        trace.summary = {"stage": stage, "steps": replaced, "reused_results": True}
    state["configured"] = list(dict.fromkeys([*state.get("configured", []), *replaced]))
    work["updated_at"] = utcnow().isoformat()
    with db.transaction() as session:
        checkpoint()
        session.add_all(attempts)
        session.execute(update(RagWork).where(RagWork.work_id == work["work_id"]).values(
            revision=RagWork.revision + 1, state=state, updated_at=work["updated_at"]))
        if job_id is not None:
            queue.finish(job_id, invalidated=invalidated,
                         progress=queue.progress_value("저장 결과 적용 완료", 1, 1), session=session)
    return {"work": overview({**work, "revision": work["revision"] + 1}), "invalidated": invalidated}
