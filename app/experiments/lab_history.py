"""데이터 화면(PDF·청킹·임베딩·검색)이 보여 주는 저장된 실행: 버전 작업의 결과(lab_runs), 단계별 작업의 결과,
팀이 함께 쓰는 보관본(공유 인덱스의 파싱 결과·직접 실행한 검색)."""
from __future__ import annotations

import json

from sqlalchemy import exists, func, select
from sqlalchemy.orm import aliased
from app.storage.models import Artifact, LabRun, RagWork, Run, WorkOutput, WorkTrace

from typing import Literal

from sqlalchemy.exc import NoResultFound
from app.experiments.workbench.results import result_page
from app.observability.tracer import new_id
from app.schemas.models import utcnow
from app.storage import db
from app.storage.artifacts import read_json, read_jsonl_row
from app.storage.status import RunStatus

LabStage = Literal["pdf", "chunking", "embedding", "retrieval"]
HistoryKind = Literal["preview", "work", "archive", "version", "index"]
WORK_STAGES = {"pdf": ("parse",), "chunking": ("chunking",), "embedding": ("embed",),
               "retrieval": ("dense", "bm25", "fusion", "rerank")}
_query_output = aliased(WorkOutput)
WORK_QUESTION = func.coalesce(select(_query_output.payload["query"]["raw_question"].as_string()).where(
    _query_output.attempt_id == WorkOutput.inputs["query"].as_string()).correlate_except(_query_output).scalar_subquery(),
    RagWork.question)
ARCHIVED_SEARCH = (Run.experiment_id.is_(None) & (Run.status == RunStatus.OK) & Run.result_path.is_not(None)
    & ~exists(select(WorkTrace.trace_id).where(WorkTrace.trace_id == Run.trace_id))
    & Run.summary["validation"].as_string().is_(None))
ARCHIVED_PDF = (Artifact.category == "parsed") & Artifact.work_id.is_(None)
DOCUMENT_VERSION = func.coalesce(LabRun.inputs["scope"].as_string() == "version", False)


def save(stage: LabStage, owner: str, label: str, inputs: dict, result: dict, *, record_id: str | None = None) -> str:
    record_id = record_id or new_id("lab")
    db.add(LabRun(record_id=record_id, stage=stage, owner=owner, label=label[:240],
                  created_at=utcnow().isoformat(), inputs=inputs, payload=result,purpose=inputs.get("purpose")))
    return record_id


def work_output(stage: LabStage, owner: str, record_id: str) -> dict:
    record = db.row(select(*WorkOutput.__table__.c, RagWork.source_file, WORK_QUESTION.label("question"),
        WorkOutput.stage.label("step")).join(RagWork, RagWork.work_id == WorkOutput.work_id).where(
            WorkOutput.attempt_id == record_id, RagWork.owner == owner, WorkOutput.stage.in_(WORK_STAGES[stage])))
    if record is None:
        raise NoResultFound("실행 기록을 찾을 수 없습니다.")
    return record


def _work_result(stage: LabStage, owner: str, record_id: str, pdf_page: int | None, offset: int, limit: int,
                 filename: str | None) -> dict:
    record = work_output(stage, owner, record_id)
    work_id, step = record.pop("work_id"), record.pop("step")
    source_file = record.pop("source_file")
    question = record.pop("question")
    inputs = record.pop("inputs")
    result = result_page(record, step, inputs, offset, limit, preview=True, pdf_page=pdf_page, filename=filename)
    if "pdf" in result:
        source_file = result["pdf"]["filename"]
    parent = {"chunking": ("pdf", "parse"), "embed": ("chunking", "chunking"),
              "bm25": ("chunking", "chunking"), "dense": ("embedding", "embed")}.get(step)
    parents = []
    if parent and inputs.get(parent[1]):
        parents.append({"stage": parent[0], "kind": "work", "record_id": inputs[parent[1]]})
    return {"kind": "work", "step": step, "work_id": work_id, "source_file": source_file, "question": question,
            "settings": result["config"], "parents": parents, "result": result}


def saved_output(stage: LabStage, owner: str, record_id: str, *, version: bool = False) -> dict:
    record = db.row(select(LabRun).where(LabRun.record_id == record_id, LabRun.stage == stage,
                                        LabRun.owner == owner, DOCUMENT_VERSION == version))
    if record is None:
        raise NoResultFound("실행 기록을 찾을 수 없습니다.")
    return record


def saved_pdf_page(owner: str, record_id: str, pdf_page: int) -> dict:
    """PDF 파싱 버전의 한 쪽. 문서 전체 결과(수 MB)를 파이썬에서 풀지 않고 SQLite 에서 그 쪽만 꺼낸다.
    page 는 해당 쪽 행 (없으면 None), document·settings·parents 는 저장된 그대로다."""
    rows = func.json_each(LabRun.payload, "$.rows").table_valued("value").alias("saved_rows")
    page = select(rows.c.value).where(func.json_extract(rows.c.value, "$.pdf_page") == pdf_page) \
        .limit(1).correlate(LabRun).scalar_subquery()
    record = db.row(select(func.json_extract(LabRun.payload, "$.documents[0]").label("document"), page.label("page"),
                           func.json_extract(LabRun.inputs, "$.settings").label("settings"),
                           func.json_extract(LabRun.inputs, "$.parents").label("parents"))
                    .where(LabRun.record_id == record_id, LabRun.stage == "pdf", LabRun.owner == owner, DOCUMENT_VERSION))
    if record is None:
        raise NoResultFound("실행 기록을 찾을 수 없습니다.")
    return {key: json.loads(value) if value is not None else None for key, value in record.items()}


def read_run(stage: LabStage, owner: str, kind: HistoryKind, record_id: str,
             pdf_page: int | None, offset: int, limit: int, *, filename: str | None = None) -> dict:
    if kind == "work":
        return _work_result(stage, owner, record_id, pdf_page, offset, limit, filename)
    if kind == "preview":
        record = saved_output(stage, owner, record_id)
        inputs = record["inputs"]
        return {"kind": "preview", "inputs": inputs, "result": record["payload"],
                "settings": inputs.get("settings", {}), "parents": inputs.get("parents", [])}
    if kind == "archive" and stage == "pdf":
        found = db.scalar(select(Artifact.path).where(Artifact.path == record_id, ARCHIVED_PDF))
        if found is not None:
            page = read_jsonl_row(found, (pdf_page or 1) - 1)
            if page is not None:
                return {"kind": "archive", "source_file": page["source_file"], "result": {"page": page}}
    elif kind == "archive" and stage == "retrieval":
        found = db.scalar(select(Run.result_path).where(Run.run_id == record_id, ARCHIVED_SEARCH))
        if found is not None:
            return {"kind": "archive", "result": read_json(found)}
    raise NoResultFound("실행 기록을 찾을 수 없습니다.")
