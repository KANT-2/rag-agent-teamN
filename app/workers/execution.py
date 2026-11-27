"""Job-local execution markers. No request bodies, credentials or model inputs."""
from contextlib import contextmanager
from contextvars import ContextVar

_observer = ContextVar('job_execution_observer', default=None)


@contextmanager
def observe(callback):
    token = _observer.set(callback)
    try:
        yield
    finally:
        _observer.reset(token)


def mark(**values):
    callback = _observer.get()
    if callback is not None:
        callback(values)


@contextmanager
def encoder_operation(name):
    from app.cancellation import checkpoint
    checkpoint()
    mark(active_operation='encoder', last_operation=name)
    try:
        yield
        checkpoint()
    except BaseException:
        # Keep the marker on failure; recovery must never replay a dead encoder.
        raise
    else:
        mark(active_operation=None)
