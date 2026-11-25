"""기존 DB 의 설정 안에 그대로 들어 있는 직접 입력(manual) 원문을 input_blobs 로 옮기고 참조로 바꾼다.

원문(문서 전체 JSON, 수 MB)이 작업 큐·버전·단계 작업·인덱스·Trace 단계·제출·산출물마다 복사되어 있던 것을
{"content_ref": {"sha256", "chars"}} 로 바꾼다. 원문 대신 참조로 계산되도록 바뀐 해시도 함께 맞춘다:
  - 제출(agent_submissions.config_hash), 실험(pipeline_config_hash), 질의 실행(runs.pipeline_config_hash·결과 JSON)
  - 설정으로 찾는 인덱스 재사용 키(index_build_heads): 같은 설정으로 다시 빌드할 때 기존 인덱스를 그대로 쓴다

모든 테이블의 텍스트 열과 JSON 산출물을 훑으므로 새로 생긴 열도 빠뜨리지 않는다. 다시 실행해도 바뀌는 것이 없다.

    API·Worker·MCP 를 멈추고 DB 를 백업한 뒤:
    RAG_DB_PATH=artifacts/lab.sqlite3 python -m scripts.migrate_manual_inputs [--dry-run]
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from typing import Any

import yaml
from sqlalchemy import text

from app.config import PipelineConfig, stable_hash
from app.storage import db, input_blobs

_MARKERS = ("manual", "content")  # JSON 키와 JSON 안 YAML 문자열('op: manual') 모두 걸리게 따옴표 없이 찾는다


def convert(value: Any, put=input_blobs.put) -> tuple[Any, int]:
    """JSON 값 안의 모든 {"op": "manual", "params": {"content": 원문}} 를 참조로 바꾼 값과 바꾼 개수."""
    if isinstance(value, list):
        items = [convert(item, put) for item in value]
        return [item for item, _ in items], sum(count for _, count in items)
    if not isinstance(value, dict):
        return value, 0
    items = {key: _convert_yaml(item, put) if key == "config_yaml" and isinstance(item, str) else convert(item, put)
             for key, item in value.items()}
    result, count = {key: item for key, (item, _) in items.items()}, sum(n for _, n in items.values())
    params = result.get("params")
    content = params.get("content") if isinstance(params, dict) else None
    if result.get("op") == "manual" and isinstance(content, str):
        rest = {key: item for key, item in params.items() if key != "content"}
        result["params"] = {**rest, "content_ref": put(content)} if content.strip() else rest
        count += 1
    return result, count


def _convert_yaml(raw: str, put) -> tuple[str, int]:
    """YAML 로 저장한 파이프라인 설정 (실험의 config_yaml, 작업 큐 payload 안의 config_yaml)."""
    if not all(marker in raw for marker in _MARKERS):
        return raw, 0
    new, count = convert(yaml.safe_load(raw), put)
    if not count or put is _count_only:  # dry-run 은 원문을 저장하지 않으므로 설정 검사(원문 읽기) 없이 개수만 센다
        return raw, count
    return PipelineConfig.model_validate(new).to_yaml(), count


def _candidates(connection, table: str, column: str):
    condition = " AND ".join(f"instr(CAST({column} AS TEXT), '{marker}') > 0" for marker in _MARKERS)
    return connection.execute(text(f'SELECT rowid, {column} FROM "{table}" WHERE {condition}'))


def _text_columns(connection) -> list[tuple[str, str]]:
    columns = []
    for (table,) in connection.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")):
        if table in ("input_blobs", "artifacts"):
            continue
        for row in connection.execute(text(f'PRAGMA table_info("{table}")')):
            if row[2].upper() in ("TEXT", "JSON", ""):
                columns.append((table, row[1]))
    return columns


def _hash(config: dict) -> str:
    return PipelineConfig.model_validate(config).config_hash()


def _count_only(content: str) -> dict:
    return {"sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(), "chars": len(content)}


def migrate(*, dry_run: bool = False) -> Counter:
    stats: Counter = Counter()
    put = _count_only if dry_run else input_blobs.put
    with db.transaction() as session:
        connection = session.connection()
        changed_indexes: list[tuple[str, dict, dict, str]] = []
        changed_runs: dict[str, str] = {}
        for table, column in _text_columns(connection):
            for rowid, raw in list(_candidates(connection, table, column)):
                if table == "experiments" and column == "config_yaml":
                    new, count = _convert_yaml(raw, put)
                    if count:
                        stats["experiments.config_yaml"] += count
                        if not dry_run:
                            connection.execute(text("UPDATE experiments SET config_yaml=:v, pipeline_config_hash=:h WHERE rowid=:r"),
                                               {"v": new, "h": _hash(yaml.safe_load(new)), "r": rowid})
                    continue
                try:
                    old = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                new, count = convert(old, put)
                if not count:
                    continue
                stats[f"{table}.{column}"] += count
                if dry_run:
                    continue
                connection.execute(text(f'UPDATE "{table}" SET {column}=:v WHERE rowid=:r'), {"v": db.dumps(new), "r": rowid})
                if table == "agent_submissions" and column == "config":
                    connection.execute(text("UPDATE agent_submissions SET config_hash=:h WHERE rowid=:r"), {"h": _hash(new), "r": rowid})
                if table == "index_versions" and column == "pipeline":
                    iv, ds = connection.execute(text("SELECT index_version, dataset_version FROM index_versions WHERE rowid=:r"),
                                                {"r": rowid}).one()
                    changed_indexes.append((iv, old, new, ds))
        for path, payload in list(connection.execute(text(
                "SELECT path, payload FROM artifacts WHERE format='json' AND instr(payload, CAST('manual' AS BLOB)) > 0 "
                "AND instr(payload, CAST('content' AS BLOB)) > 0"))):
            old = json.loads(payload)
            new, count = convert(old, put)
            if not count:
                continue
            stats["artifacts"] += count
            if dry_run:
                continue
            if path.startswith("runs/") and isinstance(new.get("config"), dict) and "config_hash" in new:
                new["config_hash"] = _hash(new["config"])
                changed_runs[new.get("run_id") or path.removeprefix("runs/").removesuffix(".json")] = new["config_hash"]
            data = db.dumps(new).encode("utf-8")
            connection.execute(text("UPDATE artifacts SET payload=:p, byte_count=:n WHERE path=:path"),
                               {"p": data, "n": len(data), "path": path})
        for run_id, config_hash in changed_runs.items():
            stats["runs.pipeline_config_hash"] += connection.execute(text(
                "UPDATE runs SET pipeline_config_hash=:h WHERE run_id=:r"), {"h": config_hash, "r": run_id}).rowcount
        for iv, old, new, ds in changed_indexes:
            # 설정만으로 만든 인덱스(빌드 키 = 설정·문서 해시)는 새 설정 해시로도 찾게 한다. 저장 결과로 만든 인덱스는
            # 작업 시도 ID 가 키에 들어가 설정으로 다시 찾지 않으므로 그대로 둔다.
            old_key = f"idx_{stable_hash({'cfg': old, 'data': ds}, 10)}"
            head = connection.execute(text("SELECT index_version FROM index_build_heads WHERE build_key=:k"), {"k": old_key}).scalar()
            if (head or old_key) != iv:
                continue
            new_key = f"idx_{stable_hash({'cfg': new, 'data': ds}, 10)}"
            stats["index_build_heads"] += connection.execute(text(
                "INSERT INTO index_build_heads (build_key, index_version) VALUES (:k, :v) ON CONFLICT(build_key) DO NOTHING"),
                {"k": new_key, "v": iv}).rowcount
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="바꿀 개수만 세고 DB 는 바꾸지 않는다")
    args = parser.parse_args()
    stats = migrate(dry_run=args.dry_run)
    for name, count in sorted(stats.items()):
        print(f"{name}: {count}")
    print("바꿀 것이 없습니다." if not stats else ("(dry-run: 바꾸지 않았습니다)" if args.dry_run else "완료"))


if __name__ == "__main__":
    main()
