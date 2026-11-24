"""데이터 화면의 버전 생성·검색을 작업 큐(kind=data_version)로 실행하고, 맡긴 사람에게 상태를 보여 준다."""
from __future__ import annotations

from sqlalchemy import select
from app.storage.models import LabRun

from typing import Any

from pydantic import BaseModel

from app.core.parsing.pdf_assets import page_count
from app.experiments import data_versions, lab_history, version_aliases
from app.pipeline.offline import require_pdf
from app.storage import db
from app.storage.status import JobStatus
from app.workers import queue
from app.workers.queue import DATA_VERSION, Progress, progress_value


def enqueue(stage: lab_history.LabStage, req: BaseModel, owner: str, key: str | None = None, *,
            total: int) -> dict:
    with db.transaction():
        job = queue.enqueue(DATA_VERSION, req.model_dump(mode="json"), owner, key=key, stage=stage,
                            progress=progress_value("실행 대기 중", 0, total))
        if req.alias.strip():
            version_aliases.save(owner, "search" if stage == "retrieval" else stage,
                                 {"kind": "preview" if stage == "retrieval" else "version", "record_id": job["job_id"],
                                  "filename": getattr(req, "filename", None)}, req.alias.strip())
    return {"job_id": job["job_id"], "status": job["status"]}


def enqueue_pdf(req: data_versions.ParseVersion, owner: str) -> dict:
    parse = data_versions.normalize_parse(req.parse)
    return enqueue("pdf", req.model_copy(update={"parse": parse}), owner, total=page_count(require_pdf(req.filename)))


def enqueue_search(req: data_versions.VersionSearch, owner: str, key: str | None = None) -> dict:
    question = req.question.strip()
    if not question:
        raise ValueError("질문을 입력하세요.")
    return enqueue("retrieval", req.model_copy(update={"question": question}), owner, key,
                   total=data_versions.SEARCH_PHASES)


def status(job_id: str, owner: str) -> dict:
    job = queue.get(job_id, kinds=(DATA_VERSION,), owner=owner)
    result = {key: job[key] for key in ("job_id", "stage", "status", "error", "progress")}
    if job["status"] == JobStatus.DONE:
        kind = "preview" if job["stage"] == "retrieval" else "version"
        result["result"] = {"stage": job["stage"], "kind": kind, "record_id": job_id}
    return result


def execute(job: dict[str, Any], key: str | None, progress: Progress) -> None:
    """작업 큐 Worker 가 부른다. 결과는 lab_runs 에 record_id=job_id 로 저장된다 (이미 저장했으면 다시 만들지 않는다)."""
    stage, request, owner, job_id = job["stage"], job["payload"], job["owner"], job["job_id"]
    saved = db.scalar(select(LabRun.record_id).where(LabRun.record_id == job_id, LabRun.owner == owner, LabRun.stage == stage))
    if saved is not None:
        return
    if stage == "pdf":
        parse_request = data_versions.ParseVersion.model_validate(request)
        progress("본문 추출 중", 0, page_count(require_pdf(parse_request.filename)))
        data_versions.create_parse(parse_request, owner, record_id=job_id, progress=progress)
    elif stage == "chunking":
        data_versions.create_chunk(data_versions.ChunkVersion.model_validate(request), owner, record_id=job_id,
                                   progress=progress)
    elif stage == "retrieval":
        data_versions.search(data_versions.VersionSearch.model_validate(request), owner, key, record_id=job_id,
                             progress=progress)
    else:
        data_versions.create_embedding(data_versions.EmbedVersion.model_validate(request), owner, key,
                                       record_id=job_id, progress=progress)
