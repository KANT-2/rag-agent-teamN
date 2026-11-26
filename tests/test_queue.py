"""공통 작업 큐의 진행 기록은 반복 쓰기를 제한하고 완료는 즉시 남긴다."""
from sqlalchemy import event, select
from app.storage import db
from app.storage.models import Job
from app.workers import queue, worker


def test_unknown_job_fails_clears_credentials_and_releases_worker(lab_env):
    job = queue.enqueue("unknown_kind", {}, "tester", key="sk-test-unknown-job")
    assert worker.run_next()
    status = queue.get(job["job_id"])
    assert status["status"] == "failed"
    assert "알 수 없는 작업 종류 unknown_kind" in status["error"]
    assert status["finished_at"] is not None
    assert db.scalar(select(Job.credential).where(Job.job_id == job["job_id"])) is None
    assert not worker.run_next()


def test_progress_throttles_unknown_totals_and_flushes_completion(lab_env, monkeypatch):
    clock, writes = [1.0], []
    monkeypatch.setattr(queue, "monotonic", lambda: clock[0])
    job = queue.enqueue(queue.BUILD_INDEX, {}, "tester")
    engine = db.get_engine()
    def updated(connection, cursor, statement, parameters, context, executemany):
        if context.compiled is not None and context.compiled.statement.is_update:
            writes.append(1)
    event.listen(engine, "after_cursor_execute", updated)
    try:
        with queue.claim(job_id=job["job_id"]) as claimed:
            assert claimed is not None
            report = queue.reporter(job["job_id"])
            report("계산 중")
            changes = len(writes)
            clock[0] += 0.1
            report("계산 중")
            assert len(writes) == changes
            clock[0] += 0.75
            report("계산 중")
            assert len(writes) == changes + 1
            clock[0] += 0.1
            report("계산 중", 2, 2)
            assert queue.get(job["job_id"])["progress"] == {"message": "계산 중", "completed": 2, "total": 2}
            assert len(writes) == changes + 2
            queue.finish(job["job_id"])
    finally:
        event.remove(engine, "after_cursor_execute", updated)


def test_index_retry_forwards_personal_key_without_putting_it_in_payload(lab_env, test_cfg, monkeypatch):
    from types import SimpleNamespace
    from app.pipeline import offline
    seen = []
    def build(cfg, owner, *, progress, openai_api_key):
        seen.append((owner, openai_api_key))
        return SimpleNamespace(index_version="test_index", chunk_count=3)
    monkeypatch.setattr(offline, "build_index", build)
    job_id = worker.queue_index_build(test_cfg.model_dump(), "local", "sk-personal-test")
    assert "sk-personal-test" not in str(queue.get(job_id))
    assert queue.credential(job_id) == "sk-personal-test"
    assert worker.run_next()
    assert seen == [("local", "sk-personal-test")]
    assert queue.get(job_id)["status"] == "done" and queue.credential(job_id) is None


def test_job_board_includes_team_members_without_payload_or_key(lab_env):
    own = queue.enqueue(queue.DATA_VERSION, {"question": "private"}, "alice", key="sk-private", stage="parse")
    other = queue.enqueue(queue.DATA_VERSION, {"question": "secret"}, "bob")
    team = queue.enqueue(queue.BUILD_INDEX, {}, "bob")
    visible = queue.list_visible("alice")
    assert {item["job_id"] for item in visible} == {own["job_id"], other["job_id"], team["job_id"]}
    assert all("payload" not in item and "credential" not in item for item in visible)
    assert "sk-private" not in str(visible) and "secret" not in str(visible)
    assert len(queue.list_visible("alice", 1)) == 1


def test_job_board_summary_counts_all_visible_jobs_and_today(lab_env):
    from datetime import timedelta
    from sqlalchemy import update
    from app.schemas.models import utcnow
    own = queue.enqueue(queue.DATA_VERSION, {}, "alice")
    queue.enqueue(queue.DATA_VERSION, {}, "bob")
    shared = queue.enqueue(queue.BUILD_INDEX, {}, "bob")
    old = queue.enqueue(queue.DATA_VERSION, {}, "alice")
    for job in (shared, old):
        with queue.claim(job_id=job["job_id"]):
            queue.finish(job["job_id"])
    db.execute(update(Job).where(Job.job_id==old["job_id"]).values(finished_at=(utcnow()-timedelta(days=2)).isoformat()))
    assert queue.visible_counts("alice") == {"queued":2,"done":2,"today_done":1,"my_unacknowledged_failed":0}
    assert len(queue.list_visible("alice", 1))==1  # summary is independent of the current page


def test_job_retry_retains_only_own_question_and_sources(lab_env):
    from app.experiments.workbench import records
    work=records.create(records.WorkRequest(source_file="sample_manual.pdf"), "alice")
    job=queue.enqueue(queue.WORK_STEP,{"question":"재시도할 질문", "sources":[],"config":{"private":"hidden"}},
                      "alice", work_id=work["work_id"],stage="generation")
    row=next(item for item in queue.list_visible("alice") if item["job_id"]==job["job_id"])
    assert row["retry"]=={"question":"재시도할 질문","sources":[]}
    assert "config" not in row["retry"] and "payload" not in row
    shared = next(row for row in queue.list_visible('bob') if row['job_id'] == job['job_id'])
    assert shared['retry'] is None
