"""Real OS locks, separate worker processes, SIGKILL and an isolated SQLite DB."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest
from sqlalchemy import update

from app.storage import db
from app.storage.models import Job
from app.workers import queue


def wait_for(read, accept=lambda value: bool(value), timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = read()
        if accept(value):
            return value
        time.sleep(.04)
    raise AssertionError(f'timed out; last value: {value}')


KIND = 'recovery_test'  # tests/worker_process_fixture.py registers this handler in the worker process


def setup_jobs():
    first = queue.enqueue(KIND, {}, 'tester', key='sk-fixture')
    second = queue.enqueue(KIND, {}, 'tester')
    return first['job_id'], second['job_id']


@pytest.fixture
def processes(lab_env, tmp_path):
    children = []
    logs = []
    def start(mode, job_id, *, supervisor=True):
        log = (tmp_path / f'worker-{len(children)}.log').open('w')
        logs.append(log)
        command = [sys.executable, str(Path(__file__).with_name('worker_process_fixture.py'))]
        if supervisor:
            command.append('--supervise')
        child = subprocess.Popen(command, env={**os.environ, 'RECOVERY_MODE': mode,
            'RECOVERY_DIR': str(tmp_path), 'RECOVERY_JOB': job_id, 'OPENAI_API_KEY': ''},
            stdout=log, stderr=subprocess.STDOUT)
        children.append(child)
        return child
    yield start
    for child in children:
        if child.poll() is None:
            child.terminate()
        try:
            child.wait(timeout=20)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
    for log in logs:
        log.close()


@pytest.mark.parametrize('mode', ['cancel', 'encoder', 'paid', 'poison'])
def test_sigkill_recovery_and_next_job_once(lab_env, tmp_path, processes, mode):
    first, second = setup_jobs()
    supervisor = processes(mode, first)
    if mode != 'poison':
        ready = wait_for(lambda: json.loads((tmp_path / 'ready.json').read_text()) if (tmp_path / 'ready.json').exists() else None)
        if mode == 'cancel':
            assert queue.cancel(first)['status'] == 'running'  # the live OS lock is respected
        os.kill(ready['pid'], signal.SIGKILL)
    expected = 'cancelled' if mode == 'cancel' else 'failed'
    result = wait_for(lambda: queue.get(first), lambda row: row['status'] == expected)
    next_result = wait_for(lambda: queue.get(second), lambda row: row['status'] == 'done')
    assert supervisor.poll() is None
    assert result['finished_at'] and next_result['finished_at']
    assert queue.credential(first) is None
    assert result['execution']['exit_signal'] == 'SIGKILL'
    assert result['retry_count'] == 0  # interrupted jobs are never resumed automatically
    assert not (tmp_path / f'done-{first}').exists() and (tmp_path / f'done-{second}').exists()
    for _ in range(3):
        queue.recover_stale()
    assert queue.get(first)['status'] == expected
    if mode != 'cancel':
        assert {'encoder': '엔코더', 'paid': '외부 API', 'poison': '자동 재개하지 않습니다'}[mode] in result['error']
    visited = [json.loads(line)['job_id'] for line in (tmp_path / 'steps.jsonl').read_text().splitlines()]
    assert visited.count(first) == 1 and visited.count(second) == 1


def test_other_worker_lock_and_results_are_preserved(lab_env, tmp_path, processes):
    first, second = setup_jobs()
    holder = processes('cancel', first, supervisor=False)
    wait_for(lambda: (tmp_path / 'ready.json').exists())
    second_worker = processes('plain', 'no-blocking-job', supervisor=False)
    wait_for(lambda: queue.get(second), lambda row: row['status'] == 'done')
    for _ in range(3):
        queue.recover_stale()
    assert queue.get(first)['status'] == 'running' and queue.get(first)['retry_count'] == 0
    assert holder.poll() is None and second_worker.poll() is None
    assert queue.cancel(first)['status'] == 'running'
    holder.kill()
    holder.wait(timeout=5)
    queue.recover_stale()
    assert queue.get(first)['status'] == 'cancelled'
    assert not (tmp_path / f'done-{first}').exists() and (tmp_path / f'done-{second}').exists()


def test_stale_candidate_is_reread_under_lock(lab_env, monkeypatch):
    job = queue.enqueue(queue.REPRODUCE_RECORD, {}, 'tester')
    db.execute(update(Job).where(Job.job_id == job['job_id']).values(status='running'))
    original = db.operation_lock
    from contextlib import contextmanager
    @contextmanager
    def changed(namespace, key, **kwargs):
        # The worker finishes after the candidate query and before the lock is acquired.
        queue.finish(key)
        with original(namespace, key, **kwargs) as acquired:
            yield acquired
    monkeypatch.setattr(db, 'operation_lock', changed)
    queue.recover_stale()
    assert queue.get(job['job_id'])['status'] == 'done'


@pytest.mark.parametrize('phase', ['before', 'loaded', 'batch'])
def test_reranking_cancels_before_loading_after_loading_and_between_batches(monkeypatch, phase):
    from app.cancellation import JobCancelled, cancellation_scope
    from app.core.reranking import cross_encoder
    cancelled = [phase == 'before']
    seen = []
    class Model:
        def predict(self, batch, **kwargs):
            seen.append(len(batch))
            cancelled[0] = True
            return [1.] * len(batch)
    def load(name):
        seen.append('load')
        if phase == 'loaded':
            cancelled[0] = True
        return Model()
    def check():
        if cancelled[0]:
            raise JobCancelled('cancel')
    monkeypatch.setattr(cross_encoder, 'load_model', load)
    with cancellation_scope(check), pytest.raises(JobCancelled):
        cross_encoder.rerank('q', [(str(i), 'text') for i in range(24)], 'fake')
    assert seen == ([] if phase == 'before' else ['load'] if phase == 'loaded' else ['load', 8])
