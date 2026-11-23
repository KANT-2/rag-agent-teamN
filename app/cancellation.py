"""Cooperative cancellation for jobs and request-scoped deadlines for Runner calls."""
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class JobCancelled(RuntimeError):
    pass


class DeadlineExceeded(TimeoutError):
    pass


_checker: ContextVar[Callable[[], None] | None] = ContextVar("job_cancellation_check", default=None)
_deadline: ContextVar[float | None] = ContextVar("request_deadline", default=None)


@contextmanager
def cancellation_scope(check: Callable[[], None]) -> Iterator[None]:
    token = _checker.set(check)
    try:
        yield
    finally:
        _checker.reset(token)


@contextmanager
def deadline_scope(deadline: float) -> Iterator[None]:
    token = _deadline.set(deadline)
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining_time() -> float | None:
    deadline = _deadline.get()
    if deadline is None:
        return None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DeadlineExceeded("요청 처리 시간이 초과되었습니다.")
    return remaining


def bounded_timeout(seconds: float) -> float:
    remaining = remaining_time()
    return seconds if remaining is None else min(seconds, remaining)


def checkpoint() -> None:
    remaining_time()
    check = _checker.get()
    if check is not None:
        check()
