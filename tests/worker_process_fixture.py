"""Subprocess worker with deterministic local model stand-ins; never used by production."""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.pipeline.work_steps import StepExecution
from app.workers import worker
from app.workers.execution import mark

mode = os.environ['RECOVERY_MODE']
directory = Path(os.environ['RECOVERY_DIR'])
original = StepExecution.run


def step(self, stage):
    with (directory / 'steps.jsonl').open('a') as stream:
        stream.write(json.dumps({'work_id': self.work['work_id'], 'stage': stage}) + '\n')
    if self.work['work_id'] == os.environ.get('RECOVERY_WORK') and stage == 'rerank':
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
    return original(self, stage)


StepExecution.run = step

if '--supervise' in sys.argv:
    from app.workers.supervisor import supervise
    supervise([sys.executable, __file__], restart_delay=.05)
else:
    worker.main(poll_seconds=.03)
