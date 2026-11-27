"""Subprocess worker with a deterministic test job kind; never used by production."""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.workers import worker
from app.workers.execution import mark

KIND = 'recovery_test'
mode = os.environ['RECOVERY_MODE']
directory = Path(os.environ['RECOVERY_DIR'])


def handler(job, key, progress):
    progress('recovery fixture')
    with (directory / 'steps.jsonl').open('a') as stream:
        stream.write(json.dumps({'job_id': job['job_id']}) + '\n')
    if job['job_id'] == os.environ.get('RECOVERY_JOB'):
        if mode in ('encoder', 'cancel'):
            mark(active_operation='encoder', last_operation='cross_encoder.predict')
        elif mode == 'paid':
            mark(external_pending=True)
        if mode == 'poison':
            os.kill(os.getpid(), 9)
        ready = directory / 'ready.json'
        if not ready.exists():
            temporary = directory / f'ready-{os.getpid()}.tmp'
            temporary.write_text(json.dumps({'pid': os.getpid()}))
            temporary.replace(ready)
            while True:
                time.sleep(.05)
    (directory / f"done-{job['job_id']}").write_text('1')
    return {'job_id': job['job_id']}


worker.HANDLERS[KIND] = handler

if '--supervise' in sys.argv:
    from app.workers.supervisor import supervise
    supervise([sys.executable, __file__], restart_delay=.05)
else:
    worker.main(poll_seconds=.03)
