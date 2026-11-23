"""단계별 Trace 기록기.

사용법
    tracer = Tracer(stage_type="online", run_id=run_id)
    with tracer.stage("dense_retrieval", input={"query": q}, config=cfg.retrieval) as st:
        results = retrieve(...)
        st.output = {"results": results}          # 크면 SQLite 산출물로 저장
        st.summary = {"n": len(results)}          # DB에 직접 저장할 짧은 요약

규칙
- 모든 단계는 trace_id 로 묶이고, 중첩된 stage는 parent_stage_id 로 연결된다.
- 입력/출력 JSON이 INLINE_LIMIT 바이트보다 크면 SQLite 산출물에 저장하고
  단계 기록에는 {"artifact": 저장 키, "summary": ...}를 남긴다.
- 예외가 발생해도 status=error 와 error_message 를 남긴 뒤 예외를 다시 던진다 (실패도 보존).
- API 키 등 민감 정보는 redact() 를 거쳐 저장한다.
- after=[단계 이름…] 로 '이 단계가 어느 단계의 결과를 받는지'를 남기면 Trace 그래프가 그 순서대로 그려진다
  (생략하면 같은 부모 아래 바로 앞 단계). operator="칸.연산자" 는 화면이 단계 내용을 어떻게 보여 줄지 고르는 데 쓴다.
"""
from __future__ import annotations

import json
import re
import time
import traceback
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from pydantic import BaseModel

from app.cancellation import JobCancelled
from app.storage import db, run_records
from app.storage.artifacts import write_json

INLINE_LIMIT = 4_000
_SECRET_KEYS = re.compile(r"(api[_-]?key|authorization|secret|token(?!s|_count|_usage))", re.I)


def new_id(prefix: str) -> str:
    return f"{prefix}_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:8]}"


def redact(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return {k: ("***" if isinstance(k, str) and _SECRET_KEYS.search(k) and isinstance(v, str) else redact(v))
                for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    return obj


class StageHandle:
    def __init__(self, stage_id: str):
        self.stage_id = stage_id
        self.output: Any = None
        self.summary: dict[str, Any] = {}
        self.artifacts: list[str] = []
        self.cache_hit: bool | None = None      # None: 캐시를 쓰지 않음(bypass)
        self.cache_key: str | None = None
        self.cache_saved_ms: float | None = None
        self.cache_saved_cost: float | None = None
        self.cache_marked = False               # 캐시 대상 단계인지 (bypass 도 '캐시 안 씀'으로 기록)
        self.after: list[str] | None = None     # 이 단계가 결과를 받는 앞 단계들 (실행 중에 더할 수 있음)

    def mark_cache(self, hit: bool | None, key: str | None, saved_ms: float | None = None,
                   saved_cost: float | None = None) -> None:
        self.cache_marked = True
        self.cache_hit, self.cache_key = hit, key
        self.cache_saved_ms = saved_ms if hit else None
        self.cache_saved_cost = saved_cost if hit else None


class Tracer:
    def __init__(self, stage_type: str = "online", run_id: str | None = None, trace_id: str | None = None,
                 work_id: str | None = None, *, record: bool = True):
        self.trace_id = trace_id or new_id("tr")
        self.run_id = run_id
        self.stage_type = stage_type
        self._stack: list[str] = []
        self._seq = 0
        self.timings: dict[str, float] = {}
        self.cache: dict[str, dict[str, Any]] = {}  # 단계 이름 → {hit, key, saved_ms, saved_cost}
        self._last: dict[str | None, str] = {}      # 부모 단계 → 그 아래에서 마지막으로 끝난 단계 이름
        self.work_id = work_id  # 개인 작업의 Trace 면 그 작업 (Trace·산출물을 주인만 본다)
        self.record = record
        if self.record and work_id is not None:
            db.get_conn().execute("INSERT INTO work_traces (trace_id, work_id) VALUES (?, ?)", (self.trace_id, work_id))

    def _store(self, seq: int, stage_name: str, kind: str, payload: Any,
               summary: dict | None = None) -> tuple[dict, list[str]]:
        if payload is None:
            return (summary or {}), []
        payload = redact(payload)
        size = len(json.dumps(payload, ensure_ascii=False, default=str).encode())
        if size <= INLINE_LIMIT:
            ref = {"inline": payload}
            if summary:
                ref["summary"] = summary
            return ref, []
        path = f"traces/{self.trace_id}/{seq:02d}_{stage_name}.{kind}.json"
        byte_count = write_json(path, payload, work_id=self.work_id)
        return {"artifact": path, "bytes": byte_count, "summary": summary or {}}, [path]

    @contextmanager
    def stage(self, name: str, input: Any = None, config: Any = None, after: list[str] | None = None,
              operator: str | None = None) -> Iterator[StageHandle]:
        if not self.record:
            yield StageHandle("")
            return
        self._seq += 1
        seq = self._seq
        stage_id = f"st_{uuid.uuid4().hex[:12]}"
        parent = self._stack[-1] if self._stack else None
        start = datetime.now(timezone.utc)
        t0 = time.perf_counter()
        cfg = redact(config) if config is not None else {}
        with db.transaction() as conn:
            input_ref, in_art = self._store(seq, name, "input", input)
            conn.execute(
                "INSERT INTO stage_traces (stage_id, trace_id, run_id, parent_stage_id, stage_name, stage_type, seq,"
                " input_reference, config_snapshot, start_time, status) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (stage_id, self.trace_id, self.run_id, parent, name, self.stage_type, seq,
                 db.dumps(input_ref), db.dumps(cfg), start.isoformat(), "running"),
            )
        handle = StageHandle(stage_id)
        handle.after = list(after) if after is not None else ([self._last[parent]] if parent in self._last else [])
        self._stack.append(stage_id)
        status, err = "ok", None
        try:
            yield handle
        except JobCancelled:
            status = "cancelled"
            raise
        except BaseException as e:  # noqa: BLE001 - 기록 후 다시 던짐
            status = "error"
            err = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=5)}"
            raise
        finally:
            self._stack.pop()
            self._last[parent] = name
            dur = (time.perf_counter() - t0) * 1000
            self.timings[name] = self.timings.get(name, 0.0) + dur
            if handle.cache_marked:
                self.cache[name] = {"hit": handle.cache_hit, "key": handle.cache_key,
                                    "saved_ms": handle.cache_saved_ms, "saved_cost": handle.cache_saved_cost}
            with db.transaction() as conn:
                out_ref, out_art = self._store(seq, name, "output", handle.output, handle.summary)
                conn.execute(
                    "UPDATE stage_traces SET output_reference=?, end_time=?, duration_ms=?, status=?, error_message=?,"
                    " artifacts=?, cache_hit=?, cache_key=?, cache_saved_ms=?, cache_saved_cost=?, depends_on=?,"
                    " operator=? WHERE stage_id=?",
                    (db.dumps(out_ref), datetime.now(timezone.utc).isoformat(), dur, status, err,
                     db.dumps(in_art + out_art + handle.artifacts),
                     None if handle.cache_hit is None else int(handle.cache_hit), handle.cache_key,
                     handle.cache_saved_ms, handle.cache_saved_cost,
                     db.dumps(list(dict.fromkeys(handle.after or []))), operator, stage_id),
                )


def load_trace(trace_id: str) -> list[dict[str, Any]]:
    return db.query(
        "SELECT * FROM stage_traces WHERE trace_id=? ORDER BY seq", (trace_id,),
        json_cols=("input_reference", "output_reference", "config_snapshot", "artifacts", "depends_on"),
    )


def load_trace_for_owner(trace_id: str, owner: str) -> list[dict[str, Any]]:
    if not run_records.trace_is_visible(trace_id, owner):
        raise KeyError("실행 기록을 찾을 수 없습니다.")
    return load_trace(trace_id)
