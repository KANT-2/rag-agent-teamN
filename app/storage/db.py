"""SQLAlchemy Session과 SQLite 연결 수명 관리.

영속 모델은 models.py에 정의한다. 읽기는 짧은 세션, 여러 쓰기는 하나의
BEGIN IMMEDIATE 트랜잭션으로 묶는다. 호출 중인 트랜잭션이 있으면 같은 세션을
사용하므로 산출물·실행 기록·작업 상태를 함께 커밋하거나 함께 롤백한다.
"""
from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

import portalocker
from pydantic import TypeAdapter
from sqlalchemy import URL, create_engine, event, inspect
from sqlalchemy.engine import Engine, Row
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.storage.models import Base

_local = threading.local()
_JSON_VALUE = TypeAdapter(Any)
_init_lock = threading.Lock()


def dumps(obj: Any) -> str:
    """Pydantic·NumPy 값을 포함한 JSON 직렬화 (ORM JSON 열과 산출물에서 공유)."""
    return json.dumps(_JSON_VALUE.dump_python(obj, mode="json"), ensure_ascii=False, default=str)


def read_only() -> bool:
    """RAG_DB_READONLY=1: open an existing DB without schema setup or writes (e.g. migrating a live production DB)."""
    return os.getenv("RAG_DB_READONLY", "").lower() in {"1", "true", "yes"}


@lru_cache(maxsize=16)
def _engine(path: Path) -> Engine:
    if read_only():
        engine = create_engine(f"sqlite+pysqlite:///file:{path}?mode=ro&uri=true", poolclass=NullPool,
                               connect_args={"timeout": 30}, json_serializer=dumps)

        @event.listens_for(engine, "connect")
        def configure_read_only(connection, _record):
            connection.isolation_level = None
            connection.execute("PRAGMA query_only=ON")
        return engine
    engine = create_engine(URL.create("sqlite+pysqlite", database=str(path)), poolclass=NullPool,
                           connect_args={"timeout": 30}, json_serializer=dumps)

    @event.listens_for(engine, "connect")
    def configure(connection, _record):
        connection.isolation_level = None
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()

    @event.listens_for(engine, "begin")
    def begin(connection):
        immediate = connection.get_execution_options().get("sqlite_immediate", False)
        connection.exec_driver_sql("BEGIN IMMEDIATE" if immediate else "BEGIN")

    # API·Worker·MCP가 빈 DB를 동시에 열어도 check-first와 CREATE가 겹치지 않게 한다.
    with portalocker.Lock(path.with_name(f".{path.name}.schema.lock"), timeout=30):
        Base.metadata.create_all(engine)
        from app.storage.migrations import migrate
        migrate(engine)
    return engine


def get_engine(path: Path | None = None) -> Engine:
    target = Path(path or get_settings().db_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with _init_lock:
        return _engine(target)


@contextmanager
def _session(*, write: bool) -> Iterator[Session]:
    current = getattr(_local, "session", None)
    if current is not None:
        yield current
        return
    with get_engine().connect().execution_options(sqlite_immediate=write) as connection:
        with Session(bind=connection, expire_on_commit=False) as current:
            _local.session = current
            try:
                with current.begin():
                    current.connection()  # 쓰기 트랜잭션은 검사·조회 전부터 잠금을 획득한다
                    yield current
            finally:
                _local.session = None


@contextmanager
def session() -> Iterator[Session]:
    """읽기 세션. 이미 쓰기 트랜잭션 안이면 그 세션을 사용한다."""
    with _session(write=False) as current:
        yield current


@contextmanager
def transaction() -> Iterator[Session]:
    """원자적으로 반영할 쓰기 단위. 예외 발생 시 전부 롤백한다."""
    with _session(write=True) as current:
        yield current


def execute_now(statement) -> None:
    """이 스레드의 쓰기 트랜잭션 안이면 그 안에서, 아니면 (읽기 세션 도중이라도) 별도 연결의 짧은 쓰기
    트랜잭션으로 바로 반영한다. 읽기 트랜잭션을 쓰기로 승격하다 다른 쓰기와 부딪히지 않게 한다."""
    current = getattr(_local, "session", None)
    if current is not None and current.connection().get_execution_options().get("sqlite_immediate"):
        current.execute(statement)
        return
    with get_engine().connect().execution_options(sqlite_immediate=True) as connection:
        with connection.begin():
            connection.execute(statement)


def to_dict(value: Base | Row | None) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, Base):
        return {prop.key: getattr(value, prop.key) for prop in inspect(value).mapper.column_attrs}
    if len(value) == 1 and isinstance(value[0], Base):
        return to_dict(value[0])
    return dict(value._mapping)


def rows(statement) -> list[dict[str, Any]]:
    with session() as current:
        return [to_dict(row) for row in current.execute(statement)]


def row(statement) -> dict[str, Any] | None:
    with session() as current:
        return to_dict(current.execute(statement).first())


def scalar(statement):
    with session() as current:
        return current.scalar(statement)


def add(record: Base) -> None:
    with transaction() as current:
        current.add(record)
        current.flush()


def execute(statement, parameters=None) -> int:
    """ORM 갱신·삭제·upsert 표현식을 실행하고 영향받은 행 수를 돌려준다."""
    with transaction() as current:
        result = current.execute(statement, parameters) if parameters is not None else current.execute(statement)
        return result.rowcount


@contextmanager
def operation_lock(namespace: str, key: str, *, timeout: float = 0) -> Iterator[bool]:
    """작업을 맡은 프로세스가 종료되면 OS가 해제하는 잠금."""
    db_path = get_settings().db_path.resolve()
    directory = db_path.parent / f".{db_path.name}.locks" / namespace
    directory.mkdir(parents=True, exist_ok=True)
    lock = portalocker.Lock(directory / f"{key}.lock", timeout=timeout)
    try:
        lock.acquire()
    except portalocker.exceptions.AlreadyLocked:
        yield False
        return
    try:
        yield True
    finally:
        lock.release()
