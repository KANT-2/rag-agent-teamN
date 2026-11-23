"""SQLite 저장소 (메타데이터, 실험, Trace, 작업 큐).

- WAL 모드: 여러 프로세스(UI, API, Worker)가 동시에 읽고, 한 번에 하나가 쓴다.
- 실험·실행·Trace 의 설정은 만든 뒤 바꾸지 않는다 (상태·결과 열만 갱신). 실패한 인덱스 빌드 행은 다시 빌드할 때 지운다.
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
from pydantic import TypeAdapter

from app.config import get_settings
from app.storage.migrations import migrate

SCHEMA = """
CREATE TABLE IF NOT EXISTS index_versions (
    index_version TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    created_by TEXT,
    dataset_version TEXT NOT NULL,
    pipeline TEXT NOT NULL,           -- 인덱스를 결정한 설정 {parse, chunking, indexes}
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

CREATE TABLE IF NOT EXISTS submission_runner_auth (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    token_digest TEXT,
    issued_at TEXT,
    CHECK ((token_digest IS NULL) = (issued_at IS NULL))
);

CREATE TABLE IF NOT EXISTS personal_openai_keys (
    subject TEXT PRIMARY KEY,
    credential TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_submissions (
    submission_id TEXT PRIMARY KEY,
    work_id TEXT NOT NULL,
    work_name TEXT NOT NULL,
    revision INTEGER NOT NULL,
    index_version TEXT NOT NULL,
    commit_sha TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    config TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    activated_at TEXT NOT NULL,
    activated_by TEXT NOT NULL,
    finished_at TEXT,
    finished_by TEXT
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

-- 사람이 쓰는 실험 해석 기록. 자동 실행 결과(experiments·runs·eval_results)와 따로 둔다.
-- 실험 하나에 기록 하나 (UNIQUE), 저장할 때마다 revision 이 1씩 오르고 저장본은 revisions 에 쌓인다.
CREATE TABLE IF NOT EXISTS experiment_notes (
    note_id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL UNIQUE,
    revision INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    experiment_attempt TEXT,        -- 마지막 저장 때 보고 있던 실행 시도 (재실행되면 화면에 알린다)
    pre_recorded_at TEXT,           -- 예상 결과·반증 기준을 처음 적은 때
    pre_recorded_status TEXT,       -- 그때 실험 상태 (created|queued 면 실행 전 기록 → 실행 후 잠금)
    verdict TEXT,                   -- 목록용 사본
    decision TEXT,                  -- 목록용 사본
    content TEXT NOT NULL,          -- NoteContent JSON
    last_request_id TEXT            -- 같은 저장 요청을 다시 보내도 한 번만 반영
);

CREATE TABLE IF NOT EXISTS experiment_note_revisions (
    note_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    saved_at TEXT NOT NULL,
    saved_by TEXT NOT NULL,
    experiment_attempt TEXT,
    content TEXT NOT NULL,
    PRIMARY KEY (note_id, revision)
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

CREATE TABLE IF NOT EXISTS api_keys (
    owner TEXT PRIMARY KEY,
    digest TEXT NOT NULL UNIQUE,
    fingerprint TEXT NOT NULL,
    hosted_domain TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_used_at TEXT,
    window_start TEXT,
    window_count INTEGER NOT NULL DEFAULT 0
);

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

CREATE TABLE IF NOT EXISTS data_version_jobs (
    job_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    stage TEXT NOT NULL,
    request TEXT NOT NULL,
    credential TEXT,
    status TEXT NOT NULL,
    progress TEXT,
    error TEXT,
    created_at TEXT NOT NULL
);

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
    cache_saved_cost REAL,      -- 적중으로 아낀 비용(LLM)
    depends_on TEXT,            -- 앞 단계 stage_id 목록 (JSON) — Trace 흐름도
    operator TEXT               -- 실행한 연산자 "칸.이름"
);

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
    kind TEXT NOT NULL,             -- build_index | build_submission_index | run_experiment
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

CREATE TABLE IF NOT EXISTS submission_index_job_credentials (
    job_id TEXT PRIMARY KEY,
    credential TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS clear_submission_index_job_credential
AFTER UPDATE OF status ON jobs
WHEN NEW.kind = 'build_submission_index' AND NEW.status IN ('done', 'failed')
BEGIN
    DELETE FROM submission_index_job_credentials WHERE job_id = NEW.job_id;
END;

CREATE TABLE IF NOT EXISTS eval_results (
    run_id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    result TEXT NOT NULL            -- EvaluationResult JSON
);

CREATE TABLE IF NOT EXISTS artifacts (
    path TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    format TEXT NOT NULL,
    byte_count INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    payload BLOB NOT NULL,
    work_id TEXT
);
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS ix_rag_work_owner_updated ON rag_work(owner, updated_at DESC);
CREATE INDEX IF NOT EXISTS ix_rag_mcp_work ON rag_mcp_snapshots(work_id, owner, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_rag_mcp_owner ON rag_mcp_snapshots(owner, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_rag_mcp_credentials_snapshot ON rag_mcp_credentials(snapshot_id);
CREATE INDEX IF NOT EXISTS ix_rag_mcp_credentials_expiry ON rag_mcp_credentials(expires_at);
CREATE INDEX IF NOT EXISTS ix_lab_runs_history ON lab_runs(owner, stage, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_lab_runs_result_path ON lab_runs(result_path);
CREATE INDEX IF NOT EXISTS ix_rag_work_jobs_latest ON rag_work_jobs(work_id, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS ix_rag_work_jobs_active ON rag_work_jobs(work_id)
    WHERE status IN ('queued', 'running');
CREATE INDEX IF NOT EXISTS ix_stage_trace ON stage_traces(trace_id, seq);
CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status, created_at);
CREATE INDEX IF NOT EXISTS ix_eval_exp ON eval_results(experiment_id);
CREATE INDEX IF NOT EXISTS ix_artifacts_category_updated ON artifacts(category, updated_at DESC, path);
CREATE INDEX IF NOT EXISTS ix_work_outputs_history ON rag_work_outputs(work_id, stage);
CREATE INDEX IF NOT EXISTS ix_data_version_jobs_queue ON data_version_jobs(status, created_at);
CREATE INDEX IF NOT EXISTS ix_data_version_jobs_owner ON data_version_jobs(owner, stage, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_runs_attempt ON runs(experiment_id, experiment_attempt);
CREATE UNIQUE INDEX IF NOT EXISTS ix_agent_submissions_active ON agent_submissions((1)) WHERE finished_at IS NULL;
"""

_local = threading.local()
_JSON_VALUE = TypeAdapter(Any)


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or get_settings().db_path)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)  # autocommit; 명시적 트랜잭션 사용
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(SCHEMA)
    migrate(conn)
    conn.executescript(INDEXES)
    return conn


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
def operation_lock(namespace: str, key: str, *, timeout: float = 0) -> Iterator[bool]:
    """SQLite를 공유하는 프로세스에 실행 중인 작업을 알린다 (namespace 는 보통 테이블 이름). 종료 시 OS가 잠금을 해제한다."""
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


def dumps(obj: Any) -> str:
    """JSON 열에 저장할 문자열. pydantic 모델·numpy 값이 섞여 있어도 JSON 값으로 바꾼다."""
    return json.dumps(_JSON_VALUE.dump_python(obj, mode="json"), ensure_ascii=False, default=str)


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
