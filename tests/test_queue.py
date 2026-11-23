"""공통 작업 큐의 진행 기록은 반복 쓰기를 제한하고 완료는 즉시 남긴다."""
from sqlalchemy import event
from app.storage import db
from app.workers import queue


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
