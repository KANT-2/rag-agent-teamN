"""저장된 단계 결과 보기: 한 쪽씩 나눠 읽고, 화면에 필요한 자료(PDF 쪽·벡터 미리보기 등)를 붙인다."""
from __future__ import annotations

from sqlalchemy import func, select
from app.storage.models import WorkOutput

from sqlalchemy.exc import NoResultFound
from app.experiments.workbench.records import (
    get_record,
    invalidate,
    read_output,
    require_stage,
    run_inputs,
)
from app.pipeline import stages
from app.pipeline.index_store import vector_preview
from app.storage import db
from app.storage.artifacts import read_jsonl_row


def _pdf_result(stage: str, record: dict, payload: dict, outputs: dict, page: int | None,
                filename: str | None) -> tuple[dict, list]:
    parsed = payload if stage == "parse" else read_output(outputs["parse"], payload=True)["payload"]
    documents = parsed["documents"]
    filename = filename or documents[0]["source_file"]
    document = next((doc for doc in documents if doc["source_file"] == filename), None)
    if document is None:
        raise NoResultFound("실행 결과에서 PDF를 찾을 수 없습니다.")
    page_count = document["page_count"]
    chunks = [row for row in payload["rows"] if row["source_file"] == filename] if stage == "chunking" else []
    if page is None:
        page = min((number for row in chunks for number in row["pdf_pages"]), default=1)
    page = min(page, max(1, page_count))
    doc_pages = (row for row in parsed["rows"] if row["source_file"] == filename)
    position, source = next(((i, row) for i, row in enumerate(doc_pages) if row["pdf_page"] == page), (None, {}))
    pdf = {"filename": filename, "page": page, "page_count": page_count, "printed_page": source.get("printed_page"),
           "section_title": source.get("section_title"), "text": source.get("text")}
    if stage == "parse":
        summary = record["summary"]
        artifact = summary.get("documents", {}).get(filename, {}).get("artifact") or summary.get("artifact")
        if artifact and position is not None:
            pdf.update(artifact=artifact, artifact_row=position + 1)
            try:
                saved = read_jsonl_row(artifact, position)
            except FileNotFoundError:
                saved = None
            if saved is not None and saved.get("pdf_page") == page:
                source = {**source, **saved}
                pdf.update(text=source.get("text"), printed_page=source.get("printed_page"),
                           section_title=source.get("section_title"))
        return pdf, [source] if source else []

    chunked = next(doc for doc in payload["documents"] if doc["source_file"] == filename)
    by_page = {int(number): start for number, start in chunked.get("page_starts", payload.get("page_starts", {})).items()}
    start = by_page.get(page)
    text = chunked["text"]
    end = min((offset for number, offset in by_page.items() if number > page), default=len(text))
    if start is not None:
        pdf.update(source_text=pdf["text"], text=text[start:end], page_start=start, page_end=end)
    return pdf, [row for row in chunks if page in row["pdf_pages"]]


def result_page(record: dict | None, stage: str, outputs: dict, offset: int, limit: int, *,
                preview: bool, pdf_page: int | None, filename: str | None = None) -> dict | None:
    """저장된 단계 결과 한 쪽(offset..offset+limit). preview 면 화면용 자료(PDF 쪽·벡터 미리보기 등)를 붙인다.
    outputs: 이 결과를 만들 때 쓴 앞 단계 결과 ID (단계 → attempt_id)."""
    if record is None:
        return None
    payload = record.pop("payload")
    record.pop("inputs", None)
    rows = payload.get("rows", [])
    if preview and stage in ("parse", "chunking"):
        record["pdf"], rows = _pdf_result(stage, record, payload, outputs, pdf_page, filename)
    elif preview and stage == "embed":
        return {**record, "index_version": payload["index_version"], **vector_preview(payload["index_version"], offset, limit)}
    elif preview and stage == "query":
        record["query"] = payload["query"]
    elif preview and stage == "generation":
        record["question"] = read_output(outputs["query"], payload=True)["payload"]["query"]["raw_question"]
        validation = db.row(select(WorkOutput.payload).where(
            WorkOutput.work_id == record["work_id"], WorkOutput.stage == "validation",
            WorkOutput.inputs["generation"].as_string() == record["attempt_id"])
            .order_by(WorkOutput.completed_at.desc()).limit(1))
        context = read_output(outputs["context"], payload=True)["payload"]["rows"]
        by_chunk = {item["chunk_id"]: item for item in context}
        record["citations"] = [{**by_chunk.get(item["chunk_id"], {}), **item}
                               for item in (validation or {}).get("payload", {}).get("rows", [])]
    elif preview and stage == "context":
        record["excluded"] = payload.get("excluded", [])
    elif preview and stage == "validation" and rows:
        context = read_output(outputs["context"], payload=True)["payload"]["rows"]
        by_chunk = {item["chunk_id"]: item for item in context}
        rows = [{**by_chunk.get(row["chunk_id"], {}), **row} for row in rows]
    if preview and stage in ("dense", "bm25", "fusion", "rerank", "context"):
        record["index_version"] = read_output(outputs["embed"])["summary"]["index_version"]
    return {**record, "rows": rows[offset:offset + limit], "total": len(rows)}


def latest_generation(work_id: str) -> dict | None:
    return db.row(select(WorkOutput).where(WorkOutput.work_id == work_id, WorkOutput.stage == "generation",
        func.length(func.trim(func.coalesce(WorkOutput.summary["answer"].as_string(), ""))) > 0)
        .order_by(WorkOutput.completed_at.desc(), WorkOutput.attempt_id.desc()).limit(1))


def last_answer_stage(work_id: str, owner: str, stage: str, *, offset: int = 0, limit: int = 20) -> dict:
    get_record(work_id, owner, shared=True)
    if stage not in stages.ONLINE:
        raise NoResultFound("답변 실행에서 이 단계를 찾을 수 없습니다.")
    answer = latest_generation(work_id)
    if answer is None:
        return {"result": None}
    if stage == "generation":
        record = answer
    elif stage == "validation":
        record = db.row(select(WorkOutput).where(WorkOutput.work_id == work_id, WorkOutput.stage == "validation",
            WorkOutput.inputs["generation"].as_string() == answer["attempt_id"])
            .order_by(WorkOutput.completed_at.desc()).limit(1))
    else:
        attempt = answer["inputs"].get(stage)
        record = read_output(attempt, payload=True) if attempt else None
    return {"result": result_page(record, stage, answer["inputs"], offset, limit, preview=True, pdf_page=None)}


def detail(work_id: str, owner: str, stage: str, offset: int, limit: int,
           preview: bool = False, pdf_page: int | None = None, filename: str | None = None) -> dict:
    require_stage(stage)
    work = get_record(work_id, owner, shared=True)
    state = work["state"]
    outputs = state["outputs"]
    baseline = work["comparison"]["outputs"] if work["comparison"] else {}
    current_id, baseline_id = outputs.get(stage), baseline.get(stage)
    current = read_output(current_id, payload=True) if current_id else None
    empty_answer = stage == "generation" and current is not None and not (current["summary"].get("answer") or "").strip()
    if stage == "generation" and (current is None or empty_answer):
        current = latest_generation(work_id) or current
    result_outputs = current["inputs"] if current and stage == "generation" else outputs
    frozen = read_output(baseline_id, payload=True) if baseline_id and baseline_id != current_id else None
    if preview and stage == "chunking" and pdf_page is None and (current or frozen):
        chosen = filename or work["state"]["source_files"][0]
        pdf_page = min((number for row in (current or frozen)["payload"]["rows"]
                        if row["source_file"] == chosen for number in row["pdf_pages"]), default=1)
    return {
        "stage": stage, "revision": work["revision"], "config": state["configs"][stage],
        "invalidates": invalidate(dict(outputs), stage),
        "inputs": [{"stage": parent, "summary": read_output(outputs[parent])["summary"] if parent in outputs else None}
                   for parent in run_inputs(stage)],
        "result": result_page(current, stage, result_outputs, offset, limit, preview=preview, pdf_page=pdf_page,
                              filename=filename),
        "previous_answer": stage == "generation" and current is not None and current["attempt_id"] != current_id,
        "empty_answer": empty_answer,
        "baseline": result_page(frozen, stage, baseline, offset, limit, preview=preview, pdf_page=pdf_page,
                                filename=filename),
        "matches_baseline": baseline_id is not None and baseline_id == current_id,
    }
