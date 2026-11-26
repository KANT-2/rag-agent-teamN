"""Remote scoring creates a fresh experiment; imported metrics remain local scores."""
import os

from sqlalchemy import select
from sqlalchemy.exc import NoResultFound

from app.config import git_commit_sha, stable_hash
from app.errors import Conflict
from app.remote_sync.service import new_id, provenance
from app.schemas.models import utcnow
from app.storage import db
from app.storage.models import Experiment, IndexVersionRecord
from app.workers import queue


def enqueue(experiment_id, owner, key=None):
    source = db.row(select(Experiment).where(Experiment.experiment_id == experiment_id))
    if not source or not provenance("experiment", experiment_id, owner):
        raise NoResultFound("가져온 실험을 찾을 수 없습니다.")
    opts = source.get("notes") or {}
    cases = (opts.get("remote_sync") or {}).get("evaluation_cases")
    if not cases and opts.get("questions"):
        cases = [{"question_id": f"q{i}", "question": q} for i, q in enumerate(opts["questions"], 1)]
    if not cases:
        raise Conflict("같은 질문 세트의 원문이 묶음에 없어요. 로컬에서 질문 세트와 함께 다시 내보내 주세요.")
    if not source["index_version"]:
        raise Conflict("이 실험에 저장된 색인이 없어요.")
    index = db.row(select(IndexVersionRecord).where(IndexVersionRecord.index_version == source["index_version"]))
    if not index or index["status"] != "ready":
        raise Conflict("가져온 색인을 먼저 준비해 주세요.")
    row = {**source, "experiment_id": new_id("exp"), "name": source["name"] + " · 원격 재채점", "owner": owner,
        "created_at": utcnow().isoformat(), "git_commit_sha": os.getenv("GIT_COMMIT_SHA") or git_commit_sha(),
        "parent_experiment_id": experiment_id, "status": "queued",
        "summary": None, "active_attempt": None, "adopted": None, "error": None,
        "dataset_version": "remote_" + stable_hash(cases, 32), "notes": {"repeats": opts.get("repeats", 1),
            "generate": opts.get("generate", True), "remote_evaluation_cases": cases,
            "data": {"index_version": source["index_version"]}, "data_owner": owner,
            "rescored_from": experiment_id}}
    with db.transaction():
        db.add(Experiment(**row))
        job = queue.enqueue(queue.RUN_EXPERIMENT, {"experiment_id": row["experiment_id"]}, owner, key=key)
    return {"experiment_id": row["experiment_id"], "job_id": job["job_id"]}
