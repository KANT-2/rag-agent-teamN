"""홈의 노선·답변·운행 정보. 개인 작업은 요청자에게 보이는 것만 포함한다."""
from datetime import timedelta
from statistics import median
from yaml import YAMLError
from sqlalchemy import func, or_, select
from app.config import PipelineConfig
from app.experiments.transit import station_for_job
from app.schemas.models import utcnow
from app.storage import access, cache, db, run_records
from app.storage.models import AgentSubmission, Experiment, IndexVersionRecord, Job, Run, StageTrace, WorkTrace
from app.workers import queue


def overview(owner: str) -> dict:
    now = utcnow()
    from app.local_time import today_start
    cutoff = today_start(now).isoformat()
    visible = or_(Job.kind.in_(queue.TEAM_VISIBLE_KINDS), Job.owner == owner)
    recent = db.rows(select(*(getattr(Job, field) for field in (*queue.STATUS_FIELDS, "payload")))
        .where(visible, or_(Job.status.in_(("queued", "running")),
                           (Job.status == "failed") & (Job.updated_at >= cutoff)))
        .order_by(Job.updated_at.desc()))
    old_filter = (visible, Job.status == "failed", Job.updated_at < cutoff)
    old = db.rows(select(*(getattr(Job, field) for field in queue.STATUS_FIELDS))
                  .where(*old_filter).order_by(Job.updated_at.desc()).limit(5))
    failures = []
    for job in recent:
        if job["status"] != "failed":
            continue
        item = {key: value for key, value in job.items() if key != "payload"}
        if job["work_id"] and job["stage"] == "generation":
            failed_stage = db.scalar(select(StageTrace.stage_name).join(WorkTrace, WorkTrace.trace_id == StageTrace.trace_id)
                .where(WorkTrace.work_id == job["work_id"], StageTrace.status == "error",
                       StageTrace.parent_stage_id.is_not(None),
                       StageTrace.start_time >= (job["started_at"] or job["created_at"]),
                       StageTrace.start_time <= job["updated_at"])
                .order_by(StageTrace.start_time.desc(), StageTrace.seq.desc()).limit(1))
            if failed_stage:
                job = {**job, "failed_stage": failed_stage}
        item["station"] = station_for_job(job)
        # /start를 다시 부르기 전 프런트에서 현재 revision과 설정을 읽는다.
        item["retry"] = ({"work_id": job["work_id"], "stage": job["stage"],
                           "question": job["payload"].get("question"), "sources": job["payload"].get("sources")}
                         if job["kind"] == "work_step" and job["owner"] == owner else None)
        if job["kind"] == queue.BUILD_INDEX and job["payload"].get("config_yaml"):
            try:
                config = PipelineConfig.from_yaml_str(job["payload"]["config_yaml"]).model_dump()
            except (ValueError, YAMLError):
                pass  # 읽을 수 없는 과거 설정은 단계 화면에서 고친다.
            else:
                item["retry"] = {"kind": "index", "config": config}
        if job["kind"] == queue.BUILD_SUBMISSION_INDEX and job["owner"] == owner and job["payload"].get("work_id"):
            item["retry"] = {"kind": "submission_index", "work_id": job["payload"]["work_id"]}
        if job["kind"] == queue.BUILD_INDEX and job["owner"] == owner and job["payload"].get("source_versions"):
            item["retry"] = {"kind": "shared_results", "sources": job["payload"]["source_versions"]}
        failures.append(item)
    submission = db.row(select(AgentSubmission).order_by(AgentSubmission.activated_at.desc()).limit(1))
    active = submission if submission and not submission["finished_at"] else None
    latest_index = db.row(select(IndexVersionRecord).where(IndexVersionRecord.status == "ready",
        IndexVersionRecord.work_id.is_(None)).order_by(IndexVersionRecord.created_at.desc()).limit(1))
    route = ({"index_version": active["index_version"], "name": active["work_name"], "source": "submission"}
             if active else {"index_version": latest_index["index_version"], "name": "최신 색인", "source": "latest"}
             if latest_index else None)
    arrivals, totals = {}, {}
    for source in ("manual", "submission"):
        rows, total = run_records.list_runs(owner, limit=5, offset=0, experiment_id=None,
                                           source=source, search="", status="ok")
        arrivals[source], totals[source] = rows, total
    durations = db.rows(select(Run.total_ms).where(Run.created_by.startswith("submission:"),
        Run.status == "ok", Run.total_ms.is_not(None), access.trace_visible(Run.trace_id, owner))
        .order_by(Run.created_at.desc()).limit(100))
    scores = db.rows(select(Experiment.experiment_id, Experiment.name, Experiment.summary)
                    .where(Experiment.summary.is_not(None)))
    best = max(({"experiment_id": e["experiment_id"], "name": e["name"], "hit_at_5": e["summary"]["hit@5"]}
                for e in scores if isinstance(e["summary"], dict) and isinstance(e["summary"].get("hit@5"), (float, int))),
               key=lambda e: e["hit_at_5"], default=None)
    station_counts = {}
    for failure in failures:
        key = failure["station"]["key"]
        station_counts[key] = station_counts.get(key, 0) + 1
    today = today_start(now).isoformat()
    counted = (Run.status == "ok", Run.created_at >= today, access.trace_visible(Run.trace_id, owner))
    today_counts = {
        "submission": db.scalar(select(func.count()).select_from(Run).where(*counted, Run.created_by.startswith("submission:"))),
        "manual": db.scalar(select(func.count()).select_from(Run).where(*counted, Run.experiment_id.is_(None),
            or_(Run.created_by.is_(None), ~Run.created_by.startswith("submission:")))),
    }
    recent_counts={}
    for source in ('manual','submission'):
        condition=Run.created_by.startswith('submission:') if source=='submission' else (Run.experiment_id.is_(None) & or_(Run.created_by.is_(None),~Run.created_by.startswith('submission:')))
        recent_counts[source]=db.scalar(select(func.count()).select_from(Run).where(Run.status=='ok',Run.created_at >= (today_start(now)-timedelta(days=6)).isoformat(),condition,access.trace_visible(Run.trace_id,owner)))
    ids=[row['trace_id'] for group in arrivals.values() for row in group]
    previews={row['trace_id']:row['answer'] for row in db.rows(select(StageTrace.trace_id,StageTrace.output_reference['inline']['answer'].as_string().label('answer')).where(StageTrace.trace_id.in_(ids),StageTrace.stage_name=='llm_generation'))}
    for group in arrivals.values():
        for row in group:row['answer_preview']=(previews.get(row['trace_id']) or '').split('\n')[0][:160]
    return {
        "route": route, "arrivals": arrivals, "arrival_counts": totals, "today_arrival_counts": today_counts, "recent_arrival_counts":recent_counts,
        "submission": ({key: submission[key] for key in ("submission_id", "work_name", "index_version",
            "activated_at", "activated_by", "finished_at")} if submission else None),
        "submission_typical_ms": median([r["total_ms"] for r in durations]) if durations else None,
        "best_experiment": best, "failures": failures, "station_failures": station_counts,
        "old_failures": [{**job, "station": station_for_job(job)} for job in old],
        "old_failure_count": db.scalar(select(func.count()).select_from(Job).where(*old_filter)),
        "active_jobs": [{key: value for key, value in job.items() if key != "payload"}
                        for job in recent if job["status"] in ("running", "queued")],
        "cache": cache.summary()["total"], "as_of": now.isoformat(),
    }
