"""Lightweight parent: restart the queue worker, never replay a dead encoder job."""
from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time
from threading import Event

from app.workers import queue
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)


def supervise(command=None, *, restart_delay: float = 2.0, stop: Event | None = None, max_restarts: int | None = None):
    logging.basicConfig(level=logging.INFO)
    stop = stop or Event()
    command = command or [sys.executable, '-m', 'app.workers.worker', '--child']
    previous = {}
    child = None

    def shutdown(signum, _frame):
        logger.info('supervisor_shutdown signal=%s', signal.Signals(signum).name)
        stop.set()
        if child is not None and child.poll() is None:
            child.terminate()

    for signum in (signal.SIGTERM, signal.SIGINT):
        previous[signum] = signal.signal(signum, shutdown)
    restarts = 0
    try:
        while not stop.is_set():
            child = subprocess.Popen(command)
            logger.info('worker_spawned pid=%s restart_count=%s supervisor_pid=%s', child.pid, restarts, os.getpid())
            while child.poll() is None and not stop.wait(.2):
                pass
            if stop.is_set() and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill()
            code = child.wait()
            name = signal.Signals(-code).name if code < 0 else None
            logger.warning('worker_exited pid=%s exit_code=%s signal=%s restart_count=%s', child.pid, code, name, restarts)
            while True:
                try:
                    queue.recover_stale(pid=child.pid, exit_info={'exit_code': code, 'exit_signal': name or 'none', 'worker_exited_at': time.time()})
                    break
                except SQLAlchemyError:
                    logger.exception('worker_recovery_failed pid=%s', child.pid)
                    if stop.wait(2):
                        break
            if stop.is_set() or (max_restarts is not None and restarts >= max_restarts):
                break
            restarts += 1
            # Back off startup crash loops; job-specific retries are limited separately by the queue.
            stop.wait(min(30, restart_delay * min(restarts, 5)))
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            child.wait(timeout=15)
        for signum, handler in previous.items():
            signal.signal(signum, handler)
