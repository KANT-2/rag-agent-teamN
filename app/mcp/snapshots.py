"""Pin saved output references and expose bounded, read-only views."""
from __future__ import annotations

import os
import re
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from app.experiments import workbench
from app.observability.tracer import new_id
from app.pipeline import stages
from app.pipeline.index_store import vector_preview
from app.schemas.models import utcnow
from app.storage import db

EVIDENCE_STAGES = ("context", "rerank", "fusion", "dense", "bm25", "chunking", "parse")
STAGE_LABELS = {key: stage.label for key, stage in stages.BY_KEY.items()}


class PinRequest(BaseModel):
    revision: int = Field(ge=0)
    side: Literal["current", "baseline"] = "current"


class PromptCopyRequest(BaseModel):
    snapshot_ids: list[str] = Field(min_length=1)


def public_url() -> str | None:
    origin = os.getenv("RAG_MCP_PUBLIC_URL", "").rstrip("/")
    return f"{origin}/mcp" if origin else None


def _metadata(snapshot: dict) -> dict:
    return {**{key: snapshot[key] for key in ("snapshot_id", "work_id", "revision", "side", "created_at", "name",
                                            "source_file", "question")},
            "stages": [{"key": key, "label": STAGE_LABELS[key]} for key in STAGE_LABELS if key in snapshot["outputs"]]}


def list_pinned(work_id: str, owner: str) -> dict:
    workbench.get_work(work_id, owner)
    pinned = db.query("SELECT * FROM rag_mcp_snapshots WHERE work_id=? AND owner=? ORDER BY created_at DESC",
                      (work_id, owner), ("outputs",))
    return {"url": public_url(), "snapshots": [_metadata(row) for row in pinned]}


def library(owner: str, offset: int = 0, limit: int | None = None) -> dict:
    rows = db.query(
        "SELECT * FROM rag_mcp_snapshots WHERE owner=? ORDER BY created_at DESC, snapshot_id DESC LIMIT ? OFFSET ?",
        (owner, limit + 1 if limit is not None else -1, offset), ("outputs",),
    )
    items = rows if limit is None else rows[:limit]
    return {"url": public_url(), "snapshots": [_metadata(row) for row in items],
            "next_offset": offset + limit if limit is not None and len(rows) > limit else None}


def pin(work_id: str, owner: str, req: PinRequest) -> dict:
    work = workbench.get_record(work_id, owner)
    workbench.check_revision(work, req.revision)
    comparison = work["comparison"] or {}
    outputs = comparison.get("outputs", {}) if req.side == "baseline" else work["state"]["outputs"]
    question = comparison.get("question", work["question"]) if req.side == "baseline" else work["question"]
    if not outputs:
        raise ValueError("완료된 단계 결과가 있어야 MCP에 고정할 수 있습니다.")
    conn = db.get_conn()
    conn.execute(
        "INSERT INTO rag_mcp_snapshots (snapshot_id, work_id, owner, revision, side, created_at, name, "
        "source_file, question, outputs) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(work_id, revision, side) DO NOTHING",
        (new_id("pin"), work_id, owner, req.revision, req.side, utcnow().isoformat(),
         comparison["name"] if req.side == "baseline" else work["name"], work["source_file"], question,
         db.dumps(outputs)),
    )
    row = conn.execute("SELECT * FROM rag_mcp_snapshots WHERE work_id=? AND owner=? AND revision=? AND side=?",
                       (work_id, owner, req.revision, req.side)).fetchone()
    return _metadata(db.row_to_dict(row, ("outputs",)))


def lookup(snapshot_id: str, work_id: str | None = None, owner: str | None = None) -> dict:
    query = "SELECT * FROM rag_mcp_snapshots WHERE snapshot_id=?"
    params = [snapshot_id]
    if owner is not None:
        query += " AND owner=?"
        params.append(owner)
    if work_id is not None:
        query += " AND work_id=?"
        params.append(work_id)
    row = db.get_conn().execute(query, params).fetchone()
    result = db.row_to_dict(row, ("outputs",))
    if result is None:
        raise KeyError("고정 결과를 찾을 수 없습니다.")
    return result


def revoke(work_id: str, owner: str, snapshot_id: str) -> None:
    with db.transaction() as conn:
        lookup(snapshot_id, work_id, owner)
        conn.execute("DELETE FROM rag_mcp_credentials WHERE snapshot_id=?", (snapshot_id,))


def overview(snapshot_id: str) -> dict:
    return _metadata(lookup(snapshot_id))


def _stage(snapshot: dict, stage: str) -> dict:
    attempt = snapshot["outputs"].get(stage)
    if attempt is None:
        raise KeyError("고정된 단계 결과가 없습니다.")
    record = workbench.read_output(attempt, payload=True)
    if record is None:
        raise KeyError("저장된 단계 결과를 찾을 수 없습니다.")
    return record


def copy_prompts(owner: str, req: PromptCopyRequest) -> dict:
    blocks = []
    roles = {"system": "시스템 지시문", "user": "사용자 메시지", "assistant": "어시스턴트 메시지"}
    for snapshot_id in dict.fromkeys(req.snapshot_ids):
        snapshot = lookup(snapshot_id, owner=owner)
        if "prompt" not in snapshot["outputs"]:
            raise ValueError("프롬프트 작성까지 끝낸 고정 결과를 선택하세요.")
        messages = _stage(snapshot, "prompt")["payload"]["rows"]
        side = "A 기준" if snapshot["side"] == "baseline" else "현재 결과"
        blocks.append("\n\n".join([
            f"## {snapshot['name']} · {side} · 버전 {snapshot['revision']}\n문서: {snapshot['source_file']}",
            *(f"### {roles.get(message['role'], message['role'])}\n{message['content']}" for message in messages),
        ]))
    return {"text": "\n\n---\n\n".join(blocks)}


def _bounded(value, max_chars: int):
    if isinstance(value, str):
        return value if len(value) <= max_chars else value[:max_chars] + "…"
    if isinstance(value, dict):
        return {key: _bounded(item, max_chars) for key, item in value.items()}
    if isinstance(value, list):
        return [_bounded(item, max_chars) for item in value]
    return value


def read_stage(snapshot_id: str, stage: str, offset: int, limit: int, char_offset: int = 0) -> dict:
    snapshot = lookup(snapshot_id)
    record = _stage(snapshot, stage)
    payload = record["payload"]
    detail = {key: payload[key] for key in ("query", "answer", "labels", "index_version") if key in payload}
    if stage == "parse":
        rows = payload["rows"]
        selected = [{key: row[key] for key in ("pdf_page", "printed_page", "text", "section_title", "section_path")
                     if key in row} for row in rows[offset:offset + limit]]
        total = len(rows)
    elif stage == "embed":
        vectors = vector_preview(payload["index_version"], offset, limit)
        total, selected = vectors["total"], vectors["rows"]
        detail["similarity"] = vectors["similarity"]
    else:
        rows = payload.get("rows", [])
        total, selected = len(rows), rows[offset:offset + limit]
        if stage == "context":
            detail["excluded_count"] = len(payload.get("excluded", []))
    if stage == "prompt":
        messages = []
        for i, row in enumerate(selected):
            start = char_offset if i == 0 else 0
            content = row["content"]
            end = start + 8000
            messages.append({**row, "content": content[start:end], "message_offset": offset + i,
                             "char_offset": start, "next_char_offset": end if end < len(content) else None})
    else:
        messages = [_bounded(row, 2500) for row in selected]
    result = {"stage": stage, "attempt_id": record["attempt_id"], "offset": offset, "total": total,
              "next_offset": offset + limit if offset + limit < total else None,
              "config": record["config"], "summary": record["summary"], **detail,
              "rows": messages}
    return result


def _evidence_rows(snapshot: dict):
    for stage in EVIDENCE_STAGES:
        if stage in snapshot["outputs"]:
            rows = _stage(snapshot, stage)["payload"]["rows"]
            if any((row.get("text") or "").strip() for row in rows):
                return stage, rows
    return None, []


def _url(snapshot: dict, item: str) -> str:
    origin = os.getenv("RAG_MCP_LAB_URL", "").rstrip("/")
    path = f"/api/rag-work/{snapshot['work_id']}/mcp-snapshots/{snapshot['snapshot_id']}/evidence/{quote(item, safe='')}"
    return origin + path if origin else ""


def _title(snapshot: dict, row: dict) -> str:
    text = row.get("section_title") or row.get("source_file") or snapshot["source_file"]
    pages = row.get("pdf_pages") or ([row["pdf_page"]] if row.get("pdf_page") else [])
    return f"{text} · PDF {', '.join(map(str, pages))}쪽" if pages else text


def search(snapshot_id: str, query: str) -> dict:
    snapshot = lookup(snapshot_id)
    tokens = set(re.findall(r"[^\W_]+", query.casefold()))
    stage, rows = _evidence_rows(snapshot)
    scores = []
    for i, row in enumerate(rows):
        haystack = " ".join((row.get("section_title") or "", row.get("text") or "")).casefold()
        score = sum(token in haystack for token in tokens)
        if score:
            scores.append((score, i))
    results = []
    for score, i in sorted(scores, key=lambda item: (-item[0], item[1]))[:10]:
        item = f"{stage}:{i}"
        results.append({"id": item, "title": _title(snapshot, rows[i]), "url": _url(snapshot, item), "score": score})
    return {"results": results}


def fetch(snapshot_id: str, item: str, *, work_id: str | None = None, owner: str | None = None) -> dict:
    snapshot = lookup(snapshot_id, work_id, owner)
    match = re.fullmatch(r"([a-z_]+):([0-9]{1,8})", item)
    if not match or match[1] not in EVIDENCE_STAGES:
        raise KeyError("근거를 찾을 수 없습니다.")
    stage, index = match[1], int(match[2])
    rows = _stage(snapshot, stage)["payload"]["rows"]
    if index >= len(rows):
        raise KeyError("근거를 찾을 수 없습니다.")
    row = rows[index]
    text = row.get("text")
    if not text:
        raise KeyError("저장된 근거 텍스트가 없습니다.")
    return {"id": item, "title": _title(snapshot, row), "text": _bounded(text, 16000), "url": _url(snapshot, item),
            "metadata": {"source_file": row.get("source_file") or snapshot["source_file"],
                         "pdf_pages": row.get("pdf_pages") or ([row["pdf_page"]] if row.get("pdf_page") else []),
                         "stage": stage, "snapshot_id": snapshot_id}}
