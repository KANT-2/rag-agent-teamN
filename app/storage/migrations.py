"""예전 SQLite 파일을 지금 스키마로 올리는 일회성 마이그레이션. PRAGMA user_version 으로 단계를 기록한다.

connect() 순서: 테이블 만들기(없으면 지금 모양으로) → migrate() → 인덱스 만들기.
새 DB 에서는 각 단계가 할 일이 없어 그냥 지나가고 user_version 만 올라간다.

여기 있는 예전 설정 변환(v1 → 연산자 설정)은 저장된 기록을 한 번 옮기는 데만 쓴다. 다른 코드에서 부르지 않는다.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable

import yaml

from app.config import get_settings


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = _columns(conn, table)
    for name, kind in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def _path_part(path: str | None, index: int) -> str | None:
    """'traces/<trace_id>/x.json' 의 index 번째 조각 (SQL 에서 path_part(path, 1) 로 쓴다)."""
    parts = (path or "").split("/")
    return parts[index] if len(parts) > index else None


# ---------------------------------------------------------------------------
# 1: 작업(rag_work) 소유 정보를 기록 곳곳에 남긴다
# ---------------------------------------------------------------------------
def _record_work_ownership(conn: sqlite3.Connection) -> None:
    _add_columns(conn, "stage_traces", {"cache_hit": "INTEGER", "cache_key": "TEXT", "cache_saved_ms": "REAL",
                                        "cache_saved_cost": "REAL", "depends_on": "TEXT", "operator": "TEXT"})
    _add_columns(conn, "rag_work_jobs", {"cancel_requested": "INTEGER NOT NULL DEFAULT 0", "request": "TEXT",
                                         "credential": "TEXT"})
    _add_columns(conn, "rag_work_outputs", {"inputs": "TEXT", "work_id": "TEXT", "stage": "TEXT",
                                            "started_at": "TEXT", "completed_at": "TEXT"})
    _add_columns(conn, "artifacts", {"work_id": "TEXT"})
    _add_columns(conn, "index_versions", {"work_id": "TEXT"})
    _add_columns(conn, "experiments", {"active_attempt": "TEXT"})
    _add_columns(conn, "runs", {"experiment_attempt": "TEXT"})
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
    _infer_artifact_owners(conn)


def _infer_artifact_owners(conn: sqlite3.Connection) -> None:
    # 산출물 키 모양: traces/<trace_id>/…, indexes/<index_version>/…, parsed/…, runs/<run_id>.json
    conn.execute("""
        UPDATE artifacts AS a SET work_id=CASE category
            WHEN 'traces' THEN (SELECT w.work_id FROM work_traces w WHERE w.trace_id=path_part(a.path, 1))
            WHEN 'indexes' THEN (SELECT i.work_id FROM index_versions i WHERE i.index_version=path_part(a.path, 1))
            WHEN 'parsed' THEN (SELECT w.work_id FROM work_traces w JOIN stage_traces t USING (trace_id),
                json_each(CASE WHEN json_valid(t.artifacts) THEN t.artifacts END) AS p WHERE p.value=a.path LIMIT 1)
            WHEN 'runs' THEN (SELECT w.work_id FROM runs r JOIN work_traces w USING (trace_id)
                WHERE r.result_path=a.path LIMIT 1)
            END
        WHERE work_id IS NULL AND category IN ('traces', 'indexes', 'parsed', 'runs')
    """)


# ---------------------------------------------------------------------------
# 2: 예전(v1) 설정 형식을 연산자 설정으로 옮긴다
# ---------------------------------------------------------------------------
_V1_DEFAULTS: dict[str, dict[str, Any]] = {
    "parse": {"parser": "pymupdf", "extract_tables": False, "strip_breadcrumb": True},
    "chunk": {"method": "section", "chunk_size": 600, "chunk_overlap": 100,
              "separators": ["\n\n", "\n", ". ", " ", ""], "prepend_section_title": True},
    "embed": {"provider": "sentence_transformers", "model": "intfloat/multilingual-e5-small", "dim": None,
              "query_prefix": "query: ", "passage_prefix": "passage: ", "batch_size": 32, "normalize": True},
    "retrieval": {"method": "dense", "top_k": 10, "use_model_filter": True, "exact_search": False, "bm25_k1": 1.5,
                  "bm25_b": 0.75, "bm25_tokenizer": "kiwi", "bm25_idf": "lucene", "candidate_k": 30, "rrf_k": 60,
                  "dense_weight": 1.0, "bm25_weight": 1.0},
    "rerank": {"enabled": False, "model": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", "candidate_k": 20},
    "context": {"top_k": 5, "max_tokens": 3000, "order": "relevance", "dedupe": True},
    "generation": {"provider": "openai", "model": "", "prompt_version": "v1", "mode": "rag", "temperature": 0.0,
                   "max_output_tokens": 800},
}
_V1_EMBED_FIELDS = {"sentence_transformers": ("model", "query_prefix", "passage_prefix", "batch_size", "normalize"),
                    "openai": ("model", "dim", "batch_size", "normalize"), "hash": ("model", "dim", "normalize")}


def _v1(data: dict[str, Any], key: str) -> dict[str, Any]:
    return {**_V1_DEFAULTS[key], **(data.get(key) or {})}


def _v1_index_part(data: dict[str, Any]) -> dict[str, Any]:
    p, c, e = _v1(data, "parse"), _v1(data, "chunk"), _v1(data, "embed")
    size = {"size": c["chunk_size"], "overlap": c["chunk_overlap"], "unit": "chars"}
    recursive = {"op": "recursive", "params": {**size, "separators": list(c["separators"]), "regex": False}}
    steps = {"fixed": [{"op": "fixed", "params": size}], "recursive": [recursive],
             "section": [{"op": "split_sections", "params": {}}, {"op": "split_model_blocks", "params": {}}, recursive],
             "page": [{"op": "split_pages", "params": {}}, recursive]}[c["method"]]
    return {
        "parse": {"op": p["parser"], "params": {"extract_tables": p["extract_tables"],
                                                "strip_breadcrumb": p["strip_breadcrumb"]}},
        "chunking": {"skip_front_matter": True, "levels": [{"name": "chunk", "within": None, "steps": steps}]},
        "indexes": [{"name": "chunk", "level": "chunk",
                     "represent": {"op": "text", "params": {"section_path": c["prepend_section_title"]}},
                     "embedder": {"op": e["provider"],
                                  "params": {k: e[k] for k in _V1_EMBED_FIELDS[e["provider"]]}}}],
    }


def _v1_pipeline(data: dict[str, Any]) -> dict[str, Any]:
    r, rr, g = _v1(data, "retrieval"), _v1(data, "rerank"), _v1(data, "generation")
    first_k = max(r["top_k"], rr["candidate_k"] if rr["enabled"] else 0)
    dense = {"op": "dense", "params": {"index": "chunk", "exact": r["exact_search"], "weight": r["dense_weight"]}}
    bm25 = {"op": "bm25", "params": {"index": "chunk", "k1": r["bm25_k1"], "b": r["bm25_b"],
                                     "tokenizer": r["bm25_tokenizer"], "idf": r["bm25_idf"], "weight": r["bm25_weight"]}}
    fuse = None
    if r["method"] == "dense":
        retrievers = [dense]
    elif r["method"] == "bm25":
        retrievers = [bm25]
    else:
        dense["params"]["top_k"] = bm25["params"]["top_k"] = max(r["candidate_k"], first_k)
        retrievers, fuse = [dense, bm25], {"op": "rrf", "params": {"k": r["rrf_k"]}}
    out = {
        "version": 2, "name": data.get("name", "baseline"), "mode": g["mode"], **_v1_index_part(data),
        "query": [{"op": "normalize", "params": {}}, {"op": "detect_models", "params": {}}],
        "retrieval": [{"name": "search", "retrievers": retrievers, "fuse": fuse, "top_k": first_k,
                       "use_model_filter": r["use_model_filter"]}],
        "post": [{"op": "rerank", "params": {"model": rr["model"], "top_k": r["top_k"]}}] if rr["enabled"] else [],
        "context": {"op": "budget", "params": _v1(data, "context")},
        "prompt": {"op": "manual_qa", "params": {"version": g["prompt_version"]}},
        "generation": {"op": g["provider"], "params": {"model": g["model"], "temperature": g["temperature"],
                                                       "max_output_tokens": g["max_output_tokens"]}},
        "validation": [{"op": "citations", "params": {}}],
    }
    if isinstance(data.get("cache"), dict):
        out["cache"] = data["cache"]
    return out


def _is_v1(data: Any) -> bool:
    return isinstance(data, dict) and data.get("version") != 2 and (
        bool({"chunk", "rerank", "embed"} & set(data)) or isinstance(data.get("retrieval"), dict))


def _upgrade_v1_configs(conn: sqlite3.Connection) -> None:
    if "parse_config" in _columns(conn, "index_versions"):
        _add_columns(conn, "index_versions", {"pipeline": "TEXT"})
        rows = conn.execute("SELECT index_version, parse_config, chunk_config, embed_config FROM index_versions")
        for iv, parse, chunk, embed in rows.fetchall():
            parse, chunk, embed = json.loads(parse), json.loads(chunk), json.loads(embed)
            if "chunking" in chunk:  # 연산자 설정으로 만든 인덱스: chunk_config 에 들어 있던 것을 옮긴다
                pipeline, retire = {"parse": parse, "chunking": chunk["chunking"], "indexes": chunk["indexes"]}, False
            else:  # 예전 산출물 배치(chunks.jsonl 순서 = 벡터 행)는 더 읽지 않는다 → 다시 빌드해야 한다
                pipeline, retire = _v1_index_part({"parse": parse, "chunk": chunk, "embed": embed}), True
            conn.execute("UPDATE index_versions SET pipeline=? WHERE index_version=?",
                         (json.dumps(pipeline, ensure_ascii=False), iv))
            if retire:
                conn.execute("UPDATE index_versions SET status='retired', error=? WHERE index_version=? "
                             "AND status='ready'", ("예전 형식의 인덱스입니다. 같은 설정으로 다시 빌드하세요.", iv))
        for column in ("parse_config", "chunk_config", "embed_config"):
            conn.execute(f"ALTER TABLE index_versions DROP COLUMN {column}")
    for experiment_id, text in conn.execute("SELECT experiment_id, config_yaml FROM experiments").fetchall():
        data = yaml.safe_load(text) or {}
        if _is_v1(data):
            converted = yaml.safe_dump(_v1_pipeline(data), allow_unicode=True, sort_keys=False)
            conn.execute("UPDATE experiments SET config_yaml=? WHERE experiment_id=?", (converted, experiment_id))
    # 실행 결과(runs/<run_id>.json)에 같이 저장한 설정도 옮긴다
    for path, payload in conn.execute("SELECT path, payload FROM artifacts WHERE category='runs' "
                                      "AND format='json'").fetchall():
        result = json.loads(payload)
        if isinstance(result, dict) and _is_v1(result.get("config")):
            result["config"] = _v1_pipeline(result["config"])
            blob = json.dumps(result, ensure_ascii=False).encode("utf-8")
            conn.execute("UPDATE artifacts SET payload=?, byte_count=? WHERE path=?", (blob, len(blob), path))


# ---------------------------------------------------------------------------
# 3: 파일로 남아 있던 예전 산출물을 DB 로 옮기고, 단계 결과의 입력 참조를 채운다
# ---------------------------------------------------------------------------
_FILE_PATTERNS = ("parsed/*.jsonl", "indexes/*/chunks.jsonl", "indexes/*/manifest.json", "indexes/*/vectors.npy",
                  "runs/*.json", "traces/*/*.json", "experiments/*/results.json")


def _import_artifact_files(conn: sqlite3.Connection) -> None:
    """artifacts/ 아래 파일을 artifacts 테이블로 복사한다 (같은 키가 이미 있으면 DB 쪽을 남긴다)."""
    root = get_settings().artifact_dir.resolve()
    for pattern in _FILE_PATTERNS:
        for path in root.glob(pattern):
            if not path.is_file():
                continue
            key = path.relative_to(root).as_posix()
            updated = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
            payload = path.read_bytes()
            conn.execute("INSERT INTO artifacts (path, category, format, byte_count, updated_at, payload) "
                         "VALUES (?,?,?,?,?,?) ON CONFLICT(path) DO NOTHING",
                         (key, key.split("/", 1)[0], path.suffix[1:], len(payload), updated, payload))
    _infer_artifact_owners(conn)


def _fill_output_inputs(conn: sqlite3.Connection) -> None:
    """입력 참조(inputs)가 없는 예전 단계 결과: 실행 시점에 각 단계의 마지막 결과(없으면 비교 기준 A 결과)를 썼다."""
    rows = conn.execute("SELECT o.attempt_id, o.work_id, o.started_at, w.comparison FROM rag_work_outputs o "
                        "JOIN rag_work w USING (work_id) WHERE o.inputs IS NULL AND o.started_at IS NOT NULL")
    for attempt_id, work_id, started_at, comparison in rows.fetchall():
        inputs = dict((json.loads(comparison) if comparison else {}).get("outputs", {}))
        earlier = conn.execute("SELECT attempt_id, stage FROM rag_work_outputs WHERE work_id=? AND completed_at<=? "
                               "ORDER BY completed_at", (work_id, started_at))
        inputs.update({stage: earlier_id for earlier_id, stage in earlier.fetchall()})
        conn.execute("UPDATE rag_work_outputs SET inputs=? WHERE attempt_id=?", (json.dumps(inputs), attempt_id))


def _import_files_and_inputs(conn: sqlite3.Connection) -> None:
    _import_artifact_files(conn)
    _fill_output_inputs(conn)


def _add_version_job_progress(conn: sqlite3.Connection) -> None:
    _add_columns(conn, "data_version_jobs", {"progress": "TEXT"})


MIGRATIONS: list[Callable[[sqlite3.Connection], None]] = [_record_work_ownership, _upgrade_v1_configs,
                                                          _import_files_and_inputs, _add_version_job_progress]
LATEST = len(MIGRATIONS)


def migrate(conn: sqlite3.Connection) -> None:
    """user_version 다음 단계부터 차례로 적용한다. 여러 프로세스가 동시에 열어도 한 번만 적용된다."""
    if conn.execute("PRAGMA user_version").fetchone()[0] >= LATEST:
        return
    conn.create_function("path_part", 2, _path_part, deterministic=True)
    conn.execute("BEGIN IMMEDIATE")
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        for step, apply in enumerate(MIGRATIONS[version:], start=version + 1):
            apply(conn)
            conn.execute(f"PRAGMA user_version={step}")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
