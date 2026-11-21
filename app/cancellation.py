"""Cooperative checks for a running workbench job; ordinary pipeline calls are unchanged."""
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class JobCancelled(RuntimeError):
    pass


_checker: ContextVar[Callable[[], None] | None] = ContextVar("job_cancellation_check", default=None)


@contextmanager
def cancellation_scope(check: Callable[[], None]) -> Iterator[None]:
    token = _checker.set(check)
    try:
        yield
    finally:
        _checker.reset(token)


def checkpoint() -> None:
    check = _checker.get()
    if check is not None:
        check()
