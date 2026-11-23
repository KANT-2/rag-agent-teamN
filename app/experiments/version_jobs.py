"""Run long data-version builds on the worker and expose owner-scoped status."""
from __future__ import annotations

from pydantic import BaseModel

from app.experiments import data_versions
from app.observability.tracer import new_id
from app.schemas.models import utcnow
from app.storage import credentials, db


def enqueue(stage: data_versions.DataStage, req: BaseModel, owner: str, key: str | None = None) -> dict:
    job_id = new_id("ver")
    db.get_conn().execute(
        "INSERT INTO data_version_jobs (job_id, owner, stage, request, credential, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, 'queued', ?)",
        (job_id, owner, stage, req.model_dump_json(), credentials.seal(key), utcnow().isoformat()),
    )
    return {"job_id": job_id, "status": "queued"}


def status(job_id: str, owner: str) -> dict:
    row = db.get_conn().execute(
        "SELECT job_id, stage, status, error FROM data_version_jobs WHERE job_id=? AND owner=?", (job_id, owner),
    ).fetchone()
    if row is None:
        raise KeyError("버전 생성 작업을 찾을 수 없습니다.")
    result = dict(row)
    if row["status"] == "done":
        result["result"] = {"stage": row["stage"], "kind": "version", "record_id": job_id}
    return result


def _create(row, key: str | None) -> None:
    stage, req, owner, job_id = row["stage"], row["request"], row["owner"], row["job_id"]
    if stage == "pdf":
        data_versions.create_parse(data_versions.ParseVersion.model_validate_json(req), owner, record_id=job_id)
    elif stage == "chunking":
        data_versions.create_chunk(data_versions.ChunkVersion.model_validate_json(req), owner, record_id=job_id)
    else:
        data_versions.create_embedding(data_versions.EmbedVersion.model_validate_json(req), owner, key, record_id=job_id)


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
