"""Run long data-version builds on the worker and expose owner-scoped status."""
from __future__ import annotations

from time import monotonic

from pydantic import BaseModel

from app.core.parsing.pdf_assets import page_count
from app.experiments import data_versions, lab_history
from app.observability.tracer import new_id
from app.pipeline.offline import require_pdf
from app.schemas.models import utcnow
from app.storage import credentials, db


def enqueue(stage: lab_history.LabStage, req: BaseModel, owner: str, key: str | None = None, *,
            progress: dict | None = None) -> dict:
    job_id = new_id("ver")
    db.get_conn().execute(
        "INSERT INTO data_version_jobs (job_id, owner, stage, request, credential, status, progress, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)",
        (job_id, owner, stage, req.model_dump_json(), credentials.seal(key),
         db.dumps(progress) if progress is not None else None, utcnow().isoformat()),
    )
    return {"job_id": job_id, "status": "queued"}


def enqueue_pdf(req: data_versions.ParseVersion, owner: str) -> dict:
    parse = data_versions.normalize_parse(req.parse)
    total = page_count(require_pdf(req.filename))
    return enqueue("pdf", req.model_copy(update={"parse": parse}), owner,
                   progress={"message": "실행 대기 중", "completed": 0, "total": total})


def enqueue_chunk(req: data_versions.ChunkVersion, owner: str) -> dict:
    return enqueue("chunking", req, owner,
                   progress={"message": "실행 대기 중", "completed": 0, "total": data_versions.CHUNK_PHASES})


def enqueue_embedding(req: data_versions.EmbedVersion, owner: str, key: str | None) -> dict:
    return enqueue("embedding", req, owner, key,
                   progress={"message": "실행 대기 중", "completed": 0, "total": data_versions.EMBED_PHASES})


def enqueue_search(req: data_versions.VersionSearch, owner: str, key: str | None = None) -> dict:
    question = req.question.strip()
    if not question:
        raise ValueError("질문을 입력하세요.")
    return enqueue("retrieval", req.model_copy(update={"question": question}), owner, key,
                   progress={"message": "실행 대기 중", "completed": 0, "total": data_versions.SEARCH_PHASES})


def status(job_id: str, owner: str) -> dict:
    row = db.get_conn().execute(
        "SELECT job_id, stage, status, error, progress FROM data_version_jobs WHERE job_id=? AND owner=?", (job_id, owner),
    ).fetchone()
    if row is None:
        raise KeyError("버전 생성 작업을 찾을 수 없습니다.")
    result = db.row_to_dict(row, ("progress",))
    if row["status"] == "done":
        kind = "preview" if row["stage"] == "retrieval" else "version"
        result["result"] = {"stage": row["stage"], "kind": kind, "record_id": job_id}
    return result


def _create(row, key: str | None) -> None:
    stage, req, owner, job_id = row["stage"], row["request"], row["owner"], row["job_id"]
    last_step, last_update = "", 0.0

    def update(step: str, completed: int, total: int) -> None:
        nonlocal last_step, last_update
        now = monotonic()
        if step != last_step or completed == total or now - last_update >= 0.75:
            progress = db.dumps({"message": step, "completed": completed, "total": total})
            db.get_conn().execute("UPDATE data_version_jobs SET progress=? WHERE job_id=?", (progress, job_id))
            last_step, last_update = step, now

    if stage == "pdf":
        parse_request = data_versions.ParseVersion.model_validate_json(req)
        total = page_count(require_pdf(parse_request.filename))
        update("본문 추출 중", 0, total)
        data_versions.create_parse(parse_request, owner, record_id=job_id, progress=update)
    elif stage == "chunking":
        data_versions.create_chunk(data_versions.ChunkVersion.model_validate_json(req), owner, record_id=job_id,
                                   progress=update)
    elif stage == "retrieval":
        data_versions.search(data_versions.VersionSearch.model_validate_json(req), owner, key, record_id=job_id,
                             progress=update)
    else:
        data_versions.create_embedding(data_versions.EmbedVersion.model_validate_json(req), owner, key,
                                       record_id=job_id, progress=update)


def run_next() -> bool:
    conn = db.get_conn()
    for candidate in conn.execute(
        "SELECT job_id FROM data_version_jobs WHERE status IN ('queued', 'running') ORDER BY created_at"
    ).fetchall():
        job_id = candidate["job_id"]
        with db.operation_lock("data_version_jobs", job_id) as acquired:
            if not acquired:
                continue
            row = conn.execute(
                "UPDATE data_version_jobs SET status='running' WHERE job_id=? AND status IN ('queued', 'running') "
                "RETURNING job_id, stage, request, owner, credential", (job_id,),
            ).fetchone()
            if row is None:
                continue
            key = None
            try:
                saved = conn.execute("SELECT 1 FROM lab_runs WHERE record_id=? AND owner=? AND stage=?",
                                     (job_id, row["owner"], row["stage"])).fetchone()
                if saved is None:
                    key = credentials.unseal(row["credential"])
                    _create(row, key)
                final_status, error = "done", None
            except Exception as exc:
                message = str(exc)
                final_status = "failed"
                error = (message.replace(key, "***") if key else message) or "버전을 저장하지 못했습니다."
            conn.execute("UPDATE data_version_jobs SET status=?, error=?, credential=NULL WHERE job_id=?",
                         (final_status, error, job_id))
            return True
    return False
