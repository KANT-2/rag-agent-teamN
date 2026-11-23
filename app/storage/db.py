"""SQLite 저장소 (메타데이터, 실험, Trace, 작업 큐).

- WAL 모드: 여러 프로세스(UI, API, Worker)가 동시에 읽고, 한 번에 하나가 쓴다.
- 실험/런/트레이스는 append-only. 기존 설정은 UPDATE 하지 않는다 (상태/결과 컬럼만 갱신).
- 산출물 본문은 artifacts 테이블에 저장하고 실행 기록에서 저장 키로 참조한다.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import portalocker

from app.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS index_versions (
    index_version TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    created_by TEXT,
    dataset_version TEXT NOT NULL,
    parse_config TEXT NOT NULL,
    chunk_config TEXT NOT NULL,
    embed_config TEXT NOT NULL,
    chunk_count INTEGER DEFAULT 0,
    embedding_dim INTEGER DEFAULT 0,
    status TEXT NOT NULL,
    trace_id TEXT,
    git_commit_sha TEXT,
    work_id TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS index_build_heads (
    build_key TEXT PRIMARY KEY,
    index_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiments (
    experiment_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    owner TEXT,
    created_at TEXT NOT NULL,
    purpose TEXT,
    hypothesis TEXT,
    parent_experiment_id TEXT,      -- 복제 원본
    changed_fields TEXT,            -- 원본 대비 변경된 설정 (JSON)
    config_yaml TEXT NOT NULL,      -- 실행 후 변경 금지
    pipeline_config_hash TEXT NOT NULL,
    dataset_name TEXT,
    dataset_version TEXT,
    index_version TEXT,
    git_commit_sha TEXT,
    status TEXT NOT NULL DEFAULT 'created',  -- created|queued|running|done|failed
    summary TEXT,                   -- 집계 지표 (JSON)
    adopted INTEGER,                -- 채택 여부
    notes TEXT,
    active_attempt TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS stage_settings (
    setting_id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    name TEXT NOT NULL,
    config TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rag_work (
    work_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_version TEXT NOT NULL,
    question TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL,
    comparison TEXT
);
CREATE INDEX IF NOT EXISTS ix_rag_work_owner_updated ON rag_work(owner, updated_at DESC);

CREATE TABLE IF NOT EXISTS rag_work_outputs (
    attempt_id TEXT PRIMARY KEY,
    config TEXT NOT NULL,
    summary TEXT NOT NULL,
    payload TEXT NOT NULL,
    trace_id TEXT,
    inputs TEXT,
    work_id TEXT,
    stage TEXT,
    started_at TEXT,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS work_traces (
    trace_id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rag_mcp_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    owner TEXT NOT NULL,
    revision INTEGER NOT NULL,
    side TEXT NOT NULL,
    created_at TEXT NOT NULL,
    name TEXT NOT NULL,
    source_file TEXT NOT NULL,
    question TEXT NOT NULL,
    outputs TEXT NOT NULL,
    UNIQUE(work_id, revision, side)
);
CREATE INDEX IF NOT EXISTS ix_rag_mcp_work ON rag_mcp_snapshots(work_id, owner, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_rag_mcp_owner ON rag_mcp_snapshots(owner, created_at DESC);

CREATE TABLE IF NOT EXISTS rag_mcp_clients (
    client_id TEXT PRIMARY KEY,
    info TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rag_mcp_credentials (
    digest TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    snapshot_id TEXT,
    expires_at INTEGER NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rag_mcp_credentials_snapshot ON rag_mcp_credentials(snapshot_id);
CREATE INDEX IF NOT EXISTS ix_rag_mcp_credentials_expiry ON rag_mcp_credentials(expires_at);

CREATE TABLE IF NOT EXISTS lab_runs (
    record_id TEXT PRIMARY KEY,
    stage TEXT NOT NULL,
    owner TEXT NOT NULL,
    label TEXT NOT NULL,
    created_at TEXT NOT NULL,
    inputs TEXT NOT NULL,
    payload TEXT,
    result_path TEXT
);
CREATE INDEX IF NOT EXISTS ix_lab_runs_history ON lab_runs(owner, stage, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_lab_runs_result_path ON lab_runs(result_path);

CREATE TABLE IF NOT EXISTS rag_work_jobs (
    job_id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    progress TEXT NOT NULL,
    error TEXT,
    invalidated TEXT,
    request TEXT,
    credential TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rag_work_jobs_latest ON rag_work_jobs(work_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS ix_rag_work_jobs_active ON rag_work_jobs(work_id)
    WHERE status IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    experiment_id TEXT,             -- 단일 질문 실행(Playground)은 NULL 가능
    experiment_attempt TEXT,
    trace_id TEXT NOT NULL,
    question_id TEXT,
    question TEXT,
    created_at TEXT NOT NULL,
    created_by TEXT,
    pipeline_config_hash TEXT,
    index_version TEXT,
    status TEXT NOT NULL,
    total_ms REAL,
    result_path TEXT,
    summary TEXT,                   -- JSON
    error TEXT
);

CREATE TABLE IF NOT EXISTS stage_traces (
    stage_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    run_id TEXT,
    parent_stage_id TEXT,
    stage_name TEXT NOT NULL,
    stage_type TEXT NOT NULL,
    seq INTEGER NOT NULL,
    input_reference TEXT,
    output_reference TEXT,
    config_snapshot TEXT,
    start_time TEXT NOT NULL,
    end_time TEXT,
    duration_ms REAL,
    status TEXT NOT NULL,
    error_message TEXT,
    artifacts TEXT,
    cache_hit INTEGER,          -- NULL: 캐시 안 씀, 0: 미적중, 1: 적중
    cache_key TEXT,
    cache_saved_ms REAL,        -- 적중으로 아낀 계산 시간(원래 계산 시간)
    cache_saved_cost REAL       -- 적중으로 아낀 비용(LLM)
);
CREATE INDEX IF NOT EXISTS ix_stage_trace ON stage_traces(trace_id, seq);

CREATE TABLE IF NOT EXISTS openai_model_catalogs (
    cache_key TEXT PRIMARY KEY,
    fetched_at REAL NOT NULL,
    models TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cache_entries (
    stage TEXT NOT NULL,
    key TEXT NOT NULL,
    kind TEXT NOT NULL,         -- json | vec:<dtype>
    value BLOB NOT NULL,
    bytes INTEGER NOT NULL,
    compute_ms REAL,            -- 처음 계산에 걸린 시간
    cost_usd REAL,
    created_at TEXT NOT NULL,
    last_hit_at TEXT,
    hits INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (stage, key)
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,             -- build_index | run_experiment
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT,
    status TEXT NOT NULL,           -- queued|running|done|failed
    started_at TEXT,
    finished_at TEXT,
    progress TEXT,
    result TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status, created_at);

CREATE TABLE IF NOT EXISTS eval_results (
    run_id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    result TEXT NOT NULL            -- EvaluationResult JSON
);
CREATE INDEX IF NOT EXISTS ix_eval_exp ON eval_results(experiment_id);

CREATE TABLE IF NOT EXISTS artifacts (
    path TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    format TEXT NOT NULL,
    byte_count INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    payload BLOB NOT NULL,
    work_id TEXT
);
CREATE INDEX IF NOT EXISTS ix_artifacts_category_updated ON artifacts(category, updated_at DESC, path);
"""

_local = threading.local()


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or get_settings().db_path)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)  # autocommit; 명시적 트랜잭션 사용
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(SCHEMA)
    _add_missing_columns(conn, "stage_traces", {"cache_hit": "INTEGER", "cache_key": "TEXT",
                                                "cache_saved_ms": "REAL", "cache_saved_cost": "REAL",
                                                "depends_on": "TEXT", "operator": "TEXT"})
    _migrate_work_records(conn)
    return conn


def _migrate_work_records(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA user_version").fetchone()[0] >= 1:
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
            _add_missing_columns(conn, "rag_work_jobs", {"cancel_requested": "INTEGER NOT NULL DEFAULT 0",
                                                        "request": "TEXT", "credential": "TEXT"})
            _add_missing_columns(conn, "rag_work_outputs", {"inputs": "TEXT", "work_id": "TEXT", "stage": "TEXT",
                                                           "started_at": "TEXT", "completed_at": "TEXT"})
            _add_missing_columns(conn, "artifacts", {"work_id": "TEXT"})
            _add_missing_columns(conn, "index_versions", {"work_id": "TEXT"})
            _add_missing_columns(conn, "experiments", {"active_attempt": "TEXT"})
            _add_missing_columns(conn, "runs", {"experiment_attempt": "TEXT"})
            conn.execute("""
                INSERT OR IGNORE INTO work_traces
                SELECT trace_id, json_extract(input_reference, '$.inline.work_id')
                FROM stage_traces WHERE stage_name='workbench_step'
                  AND json_extract(input_reference, '$.inline.work_id') IS NOT NULL
            """)
            conn.execute("""
                UPDATE rag_work_outputs AS o SET (work_id, stage, started_at, completed_at) = (
                    SELECT w.work_id, json_extract(t.input_reference, '$.inline.stage'), t.start_time, t.end_time
                    FROM work_traces w JOIN stage_traces t USING (trace_id)
                    WHERE w.trace_id=o.trace_id AND t.stage_name='workbench_step' LIMIT 1
                ) WHERE o.work_id IS NULL
            """)
            conn.execute("""
                UPDATE index_versions AS i SET work_id=(
                    SELECT o.work_id FROM rag_work_outputs o WHERE o.stage='embed'
                        AND json_extract(o.payload, '$.index_version')=i.index_version LIMIT 1
                ) WHERE i.work_id IS NULL
            """)
            conn.execute("INSERT OR IGNORE INTO work_traces SELECT trace_id, work_id FROM index_versions "
                         "WHERE work_id IS NOT NULL AND trace_id IS NOT NULL")
            conn.execute("INSERT OR IGNORE INTO work_traces SELECT r.trace_id, i.work_id FROM runs r "
                         "JOIN index_versions i USING (index_version) WHERE i.work_id IS NOT NULL")
            conn.execute("""
                UPDATE artifacts AS a SET work_id=CASE category
                    WHEN 'traces' THEN (SELECT w.work_id FROM work_traces w WHERE
                        w.trace_id=substr(a.path, 8, instr(substr(a.path, 8), '/') - 1))
                    WHEN 'indexes' THEN (SELECT i.work_id FROM index_versions i WHERE
                        i.index_version=substr(a.path, 9, instr(substr(a.path, 9), '/') - 1))
                    WHEN 'parsed' THEN (SELECT w.work_id FROM work_traces w JOIN stage_traces t USING (trace_id),
                        json_each(CASE WHEN json_valid(t.artifacts) THEN t.artifacts END) AS p WHERE p.value=a.path LIMIT 1)
                    WHEN 'runs' THEN (SELECT w.work_id FROM runs r JOIN work_traces w USING (trace_id)
                        WHERE r.result_path=a.path LIMIT 1)
                    END
                WHERE work_id IS NULL AND category IN ('traces', 'indexes', 'parsed', 'runs')
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS ix_work_outputs_history ON rag_work_outputs(work_id, stage)")
            conn.execute("CREATE INDEX IF NOT EXISTS ix_runs_attempt ON runs(experiment_id, experiment_attempt)")
            conn.execute("PRAGMA user_version=1")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def _add_missing_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    """예전 DB에 새 열을 더한다. 다른 프로세스가 먼저 더했으면 그대로 둔다."""
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, kind in columns.items():
        if name not in existing:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc):
                    raise


def get_conn() -> sqlite3.Connection:
    """스레드별 커넥션 캐시 (db 경로가 바뀌면 새로 연결 — 테스트용)."""
    path = str(get_settings().db_path)
    conn = getattr(_local, "conn", None)
    if conn is None or getattr(_local, "path", None) != path:
        conn = connect(Path(path))
        _local.conn, _local.path = conn, path
    return conn


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


@contextmanager
def operation_lock(table: str, row_id: str, *, timeout: float = 0) -> Iterator[bool]:
    """SQLite를 공유하는 프로세스에 실행 중인 작업을 알린다. 종료 시 OS가 잠금을 해제한다."""
    db_path = get_settings().db_path.resolve()
    directory = db_path.parent / f".{db_path.name}.locks" / table
    directory.mkdir(parents=True, exist_ok=True)
    lock = portalocker.Lock(directory / f"{row_id}.lock", timeout=timeout)
    try:
        lock.acquire()
    except portalocker.exceptions.AlreadyLocked:
        yield False
        return
    try:
        yield True
    finally:
        lock.release()


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def row_to_dict(row: sqlite3.Row | None, json_cols: tuple[str, ...] = ()) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for c in json_cols:
        if d.get(c):
            try:
                d[c] = json.loads(d[c])
            except (TypeError, json.JSONDecodeError):
                pass
    return d


def query(sql: str, params: tuple = (), json_cols: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    return [row_to_dict(r, json_cols) for r in get_conn().execute(sql, params).fetchall()]  # type: ignore[misc]
