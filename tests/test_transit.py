from app.experiments.transit import station_for_job


def test_failure_station_mapping_uses_explicit_stage_then_pipeline_progress():
    assert station_for_job({"kind": "work_step", "stage": "parse"})["key"] == "pdf"
    assert station_for_job({"kind": "data_version", "payload": {"stage": "chunking"}})["key"] == "chunking"
    assert station_for_job({"kind": "build_index", "progress": {"message": "파싱: manual.pdf"}})["key"] == "pdf"
    assert station_for_job({"kind": "build_index", "progress": {"message": "임베딩: 100 청크"}})["key"] == "embedding"
    assert station_for_job({"kind": "run_experiment"})["key"] == "experiments"
    assert station_for_job({"stage": "generation", "failed_stage": "query_embedding"})["key"] == "retrieval"
    assert station_for_job({"stage": "generation", "failed_stage": "citation_validation"})["key"] == "validation"


def test_overview_scopes_failures_and_folds_older_than_24_hours(lab_env):
    from datetime import timedelta
    from app.experiments.home_overview import overview
    from app.schemas.models import utcnow
    from app.storage import db
    from app.storage.models import Job
    now = utcnow()
    for name, owner, hours, kind, stage in (
        ("recent", "alice", 2, "data_version", "pdf"),
        ("old", "alice", 25, "data_version", "chunking"),
        ("private", "bob", 1, "data_version", "embedding"),
        ("shared", "bob", 1, "build_index", None),
    ):
        date = (now - timedelta(hours=hours)).isoformat()
        db.add(Job(job_id=name, kind=kind, owner=owner, stage=stage, status="failed", payload={}, progress={},
                   error="키가 없어요", created_at=date, updated_at=date))
    data = overview("alice")
    assert {j["job_id"] for j in data["failures"]} == {"recent", "private", "shared"}
    assert data["old_failure_count"] == 1
    assert data["station_failures"] == {"pdf": 1, "embedding": 2}
    assert data["active_jobs"] == []
    assert data["route"] is None and data["best_experiment"] is None
    assert data["arrival_counts"] == {"manual": 0, "submission": 0}


def test_shared_index_failures_offer_existing_build_api_and_tolerate_old_yaml(lab_env, test_cfg):
    from app.experiments.home_overview import overview
    from app.workers import queue
    good = queue.enqueue(queue.BUILD_INDEX, {"config_yaml": test_cfg.to_yaml()}, "alice", key="sk-retry-test")
    bad = queue.enqueue(queue.BUILD_INDEX, {"config_yaml": "[broken"}, "alice")
    for job, message in ((good, "OpenAI 키가 없어요"), (bad, "이전 설정을 읽지 못했어요")):
        with queue.claim(job_id=job["job_id"]):
            queue.fail(job["job_id"], ValueError(message))
    failures = {job["job_id"]: job for job in overview("bob")["failures"]}
    assert failures[good["job_id"]]["retry"] == {"kind": "index", "config": test_cfg.model_dump()}
    assert failures[bad["job_id"]]["retry"] is None
    assert "sk-retry-test" not in str(failures)


def test_private_submission_index_retry_only_returns_to_its_owner(lab_env):
    from app.experiments.home_overview import overview
    from app.workers import queue
    job = queue.enqueue(queue.BUILD_SUBMISSION_INDEX, {"work_id": "private_work"}, "alice")
    with queue.claim(job_id=job["job_id"]):
        queue.fail(job["job_id"], ValueError("OpenAI 키가 없어요"))
    assert overview("alice")["failures"][0]["retry"] == {"kind": "submission_index", "work_id": "private_work"}
    assert overview("bob")["failures"][0]["retry"] is None
