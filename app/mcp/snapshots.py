"""Pin saved output references and expose bounded, read-only views."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from app.storage.models import McpSnapshot, WorkOutput

import os
import re
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from sqlalchemy.exc import NoResultFound
from app.experiments.workbench import records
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
    attempts = [snapshot["outputs"][stage] for stage in ("parse", "chunking") if stage in snapshot["outputs"]]
    summaries = db.rows(select(WorkOutput.summary).where(WorkOutput.attempt_id.in_(attempts))) if attempts else []
    files = list(dict.fromkeys(filename for row in summaries for filename in row["summary"].get("documents", [])))
    return {**{key: snapshot[key] for key in ("snapshot_id", "work_id", "revision", "side", "created_at", "name",
                                            "source_file", "question")},
            "source_files": files or [snapshot["source_file"]],
            "stages": [{"key": key, "label": STAGE_LABELS[key]} for key in STAGE_LABELS if key in snapshot["outputs"]]}


def _pinned(owner: str, offset: int = 0, limit: int | None = None) -> list[dict]:
    statement = select(McpSnapshot).where(McpSnapshot.owner == owner).order_by(
        McpSnapshot.created_at.desc(), McpSnapshot.snapshot_id.desc()).offset(offset)
    return db.rows(statement.limit(limit + 1) if limit is not None else statement)


def library(owner: str, offset: int = 0, limit: int | None = None) -> dict:
    rows = _pinned(owner, offset, limit)
    items = rows if limit is None else rows[:limit]
    return {"url": public_url(), "snapshots": [_metadata(row) for row in items],
            "next_offset": offset + limit if limit is not None and len(rows) > limit else None}


def pin(work_id: str, owner: str, req: PinRequest) -> dict:
    with db.transaction():
        work = records.get_record(work_id, owner)
        records.check_revision(work, req.revision)
        comparison = work["comparison"] or {}
        outputs = comparison.get("outputs", {}) if req.side == "baseline" else work["state"]["outputs"]
        question = comparison.get("question", work["question"]) if req.side == "baseline" else work["question"]
        if not outputs:
            raise ValueError("완료된 단계 결과가 있어야 MCP에 고정할 수 있습니다.")
        statement = insert(McpSnapshot).values(snapshot_id=new_id("pin"), work_id=work_id, owner=owner,
            revision=req.revision, side=req.side, created_at=utcnow().isoformat(),
            name=comparison["name"] if req.side == "baseline" else work["name"],
            source_file=work["source_file"], question=question, outputs=outputs)
        db.execute(statement.on_conflict_do_nothing(index_elements=[McpSnapshot.work_id, McpSnapshot.revision, McpSnapshot.side]))
        saved = db.row(select(McpSnapshot).where(McpSnapshot.work_id == work_id, McpSnapshot.owner == owner,
                                               McpSnapshot.revision == req.revision, McpSnapshot.side == req.side))
        return _metadata(saved)


def lookup(snapshot_id: str, work_id: str | None = None, owner: str | None = None) -> dict:
    statement = select(McpSnapshot).where(McpSnapshot.snapshot_id == snapshot_id)
    if owner is not None:
        statement = statement.where(McpSnapshot.owner == owner)
    if work_id is not None:
        statement = statement.where(McpSnapshot.work_id == work_id)
    result = db.row(statement)
    if result is None:
        raise NoResultFound("고정 결과를 찾을 수 없습니다.")
    return result


def overview(snapshot_id: str) -> dict:
    return _metadata(lookup(snapshot_id))


def _stage(snapshot: dict, stage: str) -> dict:
    attempt = snapshot["outputs"].get(stage)
    if attempt is None:
        raise NoResultFound("고정된 단계 결과가 없습니다.")
    record = records.read_output(attempt, payload=True)
    if record is None:
        raise NoResultFound("저장된 단계 결과를 찾을 수 없습니다.")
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
        selected = [{key: row[key] for key in ("source_file", "pdf_page", "printed_page", "text", "section_title", "section_path")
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
    result = {"snapshot": _metadata(snapshot), "stage": stage, "attempt_id": record["attempt_id"], "offset": offset, "total": total,
              "next_offset": offset + limit if offset + limit < total else None,
              "config": record["config"], "summary": record["summary"], **detail,
              "rows": messages}
    return result


def _has_text(rows: list[dict]) -> bool:
    return any((row.get("text") or "").strip() for row in rows)


def _evidence_rows(snapshot: dict, preloaded: dict[str, dict] | None = None) -> tuple[str | None, list[dict]]:
    """근거로 쓸 단계 결과: EVIDENCE_STAGES 순서에서 텍스트가 있는 첫 단계. preloaded: 미리 읽어 둔 결과 (attempt_id → payload)."""
    for stage in EVIDENCE_STAGES:
        attempt = snapshot["outputs"].get(stage)
        if attempt is None:
            continue
        payload = (preloaded or {}).get(attempt) or _stage(snapshot, stage)["payload"]
        if _has_text(payload["rows"]):
            return stage, payload["rows"]
    return None, []


def _first_evidence_payloads(snapshots: list[dict]) -> dict[str, dict]:
    attempts = {next((item["outputs"][stage] for stage in EVIDENCE_STAGES if stage in item["outputs"]), None)
                for item in snapshots}
    attempts.discard(None)
    if not attempts:
        return {}
    return {record["attempt_id"]: record["payload"] for record in db.rows(select(WorkOutput.attempt_id, WorkOutput.payload)
                                                                          .where(WorkOutput.attempt_id.in_(attempts)))}


def _url(snapshot: dict, item: str) -> str:
    origin = os.getenv("RAG_MCP_LAB_URL", "").rstrip("/")
    path = f"/api/rag-work/{snapshot['work_id']}/mcp-snapshots/{snapshot['snapshot_id']}/evidence/{quote(item, safe='')}"
    return origin + path if origin else ""


def _title(snapshot: dict, row: dict) -> str:
    text = row.get("section_title") or row.get("source_file") or snapshot["source_file"]
    pages = row.get("pdf_pages") or ([row["pdf_page"]] if row.get("pdf_page") else [])
    return f"{text} · PDF {', '.join(map(str, pages))}쪽" if pages else text


def _search_snapshot(snapshot: dict, tokens: set[str], preloaded: dict[str, dict] | None = None,
                     source_files: list[str] | None = None) -> list[dict]:
    stage, rows = _evidence_rows(snapshot, preloaded)
    scores = []
    for i, row in enumerate(rows):
        if source_files is not None and (row.get("source_file") or snapshot["source_file"]) not in source_files:
            continue
        haystack = " ".join((row.get("section_title") or "", row.get("text") or "")).casefold()
        score = sum(token in haystack for token in tokens)
        if score:
            scores.append((score, i))
    results = []
    for score, i in sorted(scores, key=lambda item: (-item[0], item[1]))[:10]:
        item = f"{stage}:{i}"
        results.append({"id": item, "title": _title(snapshot, rows[i]), "url": _url(snapshot, item), "score": score,
                        "snapshot_id": snapshot["snapshot_id"], "stage": stage,
                        "source_file": rows[i].get("source_file") or snapshot["source_file"]})
    return results


def _tokens(query: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", query.casefold()))


def search(snapshot_id: str, query: str) -> dict:
    return {"results": _search_snapshot(lookup(snapshot_id), _tokens(query))}


def search_library(owner: str, query: str, limit: int = 10, *, snapshot_ids: list[str] | None = None,
                   source_files: list[str] | None = None) -> dict:
    """지정한 고정 결과·문서만 검색한다. 생략 시 내 고정 결과 전체가 범위다."""
    pinned = _pinned(owner) if snapshot_ids is None else [lookup(key, owner=owner) for key in dict.fromkeys(snapshot_ids)]
    if snapshot_ids is not None:
        pinned.sort(key=lambda row: (row["created_at"], row["snapshot_id"]), reverse=True)
    preloaded = _first_evidence_payloads(pinned)
    tokens = _tokens(query)
    matches = []
    searched = []
    for snapshot in pinned:
        pin_id = snapshot["snapshot_id"]
        stage, _ = _evidence_rows(snapshot, preloaded)
        searched.append({**_metadata(snapshot), "evidence_stage": stage})
        for rank, hit in enumerate(_search_snapshot(snapshot, tokens, preloaded, source_files)):
            matches.append(((-hit["score"], rank),
                            {**hit, "id": f"{pin_id}/{hit['id']}", "title": f"{snapshot['name']} · {hit['title']}"}))
    return {"results": [hit for _, hit in sorted(matches, key=lambda item: item[0])[:limit]],
            "scope": {"selection": "all_owned_pins" if snapshot_ids is None else "explicit_snapshot_ids",
                      "snapshots": searched, "source_files": source_files,
                      "evidence_stage_priority": list(EVIDENCE_STAGES),
                      "ranking": "Matched keyword count descending; then row rank; then newest pin. Up to 10 results. "
                                 "Only the first stage with saved text in each pin is searched."}}


def fetch(snapshot_id: str, item: str, *, work_id: str | None = None, owner: str | None = None) -> dict:
    snapshot = lookup(snapshot_id, work_id, owner)
    match = re.fullmatch(r"([a-z_]+):([0-9]{1,8})", item)
    if not match or match[1] not in EVIDENCE_STAGES:
        raise NoResultFound("근거를 찾을 수 없습니다.")
    stage, index = match[1], int(match[2])
    rows = _stage(snapshot, stage)["payload"]["rows"]
    if index >= len(rows):
        raise NoResultFound("근거를 찾을 수 없습니다.")
    row = rows[index]
    text = row.get("text")
    if not text:
        raise NoResultFound("저장된 근거 텍스트가 없습니다.")
    return {"id": item, "title": _title(snapshot, row), "text": _bounded(text, 16000), "url": _url(snapshot, item),
            "metadata": {"source_file": row.get("source_file") or snapshot["source_file"],
                         "pdf_pages": row.get("pdf_pages") or ([row["pdf_page"]] if row.get("pdf_page") else []),
                         "stage": stage, "snapshot_id": snapshot_id}}
