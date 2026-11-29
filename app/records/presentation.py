"""Read-only, bounded page models derived exclusively from committed record files."""
from __future__ import annotations

import csv
import json
import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any

import yaml

from app.records import document_views, pipeline_views, question_map, question_views, report_views, store, work_views
from app.records.files import count_rows, iter_jsonl
from app.records.paging import page_jsonl, selected_rows

CATEGORIES = {
    "web_experiment": "평가 실험", "server_experiment": "평가 실험",
    "web_experiment_published": "분석 보고서", "web_work": "단계별 작업",
    "web_lab_run": "문서 처리", "web_submission": "제출 이력",
    "web_run": "질의 실행", "research_catalog": "연구 자료",
}

def _build_evidence(record: dict) -> dict | None:
    from sqlalchemy import select
    from app.storage import db
    from app.storage.models import ExperimentRecord
    version = (record['manifest'].get('index') or {}).get('index_version')
    if not version:
        return None
    return db.row(select(ExperimentRecord.record_id, ExperimentRecord.manifest).where(
        ExperimentRecord.manifest['source']['kind'].as_string() == 'index_trace_evidence',
        ExperimentRecord.manifest['source']['index_version'].as_string() == version).limit(1))


def bounded(value: Any, depth: int = 0) -> Any:
    if depth > 7:
        return f"{len(value):,}개 항목" if isinstance(value, (dict, list)) else str(value)[:1000]
    if isinstance(value, str):
        if len(value) < 100_000 and value.lstrip().startswith(("{", "[")):
            try:
                return bounded(json.loads(value), depth + 1)
            except ValueError:
                pass
        return value[:16000] + ("\n… 전체 내용은 원본 파일에서 확인할 수 있습니다." if len(value) > 16000 else "")
    if isinstance(value, dict):
        return {k: bounded(v, depth + 1) for k, v in list(value.items())[:50]}
    if isinstance(value, list):
        return [bounded(v, depth + 1) for v in value[:40]]
    return value


def _context(record_id: str) -> tuple[dict, dict, dict, dict]:
    record = store.get_record(record_id)
    files = record["manifest"]["files"]
    metadata = next((store.read_json(record, p) for p in ("lab_run.json", "work.json", "submission.json", "experiment.json") if p in files), {})
    config = store.read_json(record, "config.json", {})
    if "config.yaml" in files:
        config = yaml.safe_load(store.file_path(record_id, "config.yaml").read_text()) or {}
    if not config:
        config = metadata.get("state", {}).get("base") or metadata.get("inputs", {}).get("settings") or metadata.get("config") or {}
    return record, metadata, config, metadata.get("payload") or {}


def _committed_verification(record: dict) -> dict | None:
    for path in ("files/feature_branch_reproduction.json", "files/paired_report.json", "files/reproduction.json"):
        data = store.read_json(record, path)
        if isinstance(data, dict):
            proof = report_views.verification(data)
            if proof.get("commit"):
                return {**proof, "path": path}
    return None


def overview(record_id: str) -> dict:
    record, meta, config, payload = _context(record_id)
    m, files = record["manifest"], record["manifest"]["files"]
    source = m.get("source", {})
    category = source.get("kind", "web_experiment" if m["kind"] == "evaluation" else "attachment")
    views = []
    def add(key, label, count=None):
        views.append({"key": key, "label": label, "count": count})
    if "index/docs.jsonl" in files or payload.get("documents"):
        add("documents", "문서 본문", files.get("index/docs.jsonl", {}).get("rows") or len(payload.get("documents", [])))
    if "index/chunks.jsonl" in files or (meta.get("stage") == "chunking" and payload.get("rows")):
        add("chunks", "청크", files.get("index/chunks.jsonl", {}).get("rows") or len(payload.get("rows", [])))
    if "results.jsonl" in files:
        add("questions", "질문·답변", files["results.jsonl"].get("rows", 0))
    if "outputs.jsonl" in files and files["outputs.jsonl"].get("rows", 0):
        add("work", "단계별 결과", files["outputs.jsonl"]["rows"])
    if any(_is_stage_file(p) for p in files):
        add("stages", "실행 과정")
    if any(p.endswith(".npy") for p in files):
        add("vectors", "임베딩")
    reports = [p for p in files if p.startswith("files/")]
    if reports or category == "research_catalog":
        add("reports", "분석 자료", len(reports))
    if config:
        add("config", "파이프라인")
    notes = []
    if "notes.md" in files:
        raw = store.file_path(record_id, "notes.md").read_text()
        blocks = re.findall(r"```json\s*\n(.*?)```", raw, re.S)
        for block in blocks:
            try:
                note = json.loads(block)
                notes.append({"content": note.get("content", note), "verdict": note.get("verdict"),
                              "decision": note.get("decision"), "updated_at": note.get("updated_at")})
            except ValueError:
                pass
        if not notes:
            notes = [{"text": raw}]
    paired = report_views.paired_material(record)
    parent_id = record.get("parent")
    parent = None
    if parent_id:
        try:
            parent = store.get_record(parent_id)
        except store.NoResultFound:
            pass
    parent_files = (parent or {}).get("manifest", {}).get("files", {})
    parent_questions = (parent_files.get("results.jsonl") or {}).get("rows")
    comparison = None
    if parent and ((parent_questions != 0 and "results.jsonl" in parent_files and "results.jsonl" in files)
                   or paired or any(p.startswith("files/") for p in parent_files)):
        comparison = "questions" if "results.jsonl" in parent_files and parent_questions != 0 else "report"
    metrics = record.get("metrics") or {}
    parent_summary = None
    if parent:
        parent_summary = {"title": parent["title"], "metrics": {
            k: v for k, v in (parent.get("metrics") or {}).items() if k in metrics and type(v) in (float, int)}}
    coverage, samples = None, {}
    if "results.jsonl" in files and metrics:
        results = str(store.file_path(record_id, "results.jsonl"))
        _, samples = question_views.metric_samples(results)
        if metrics.get("context_evidence_complete_rate") is not None:
            coverage = question_views.context_coverage(results)
    document_stats = document_views.document_stats(record)
    counts = []
    for key, label in [("documents", "문서"), ("chunks", "청크"), ("questions", "문항"), ("work", "단계 실행")]:
        view = next((v for v in views if v["key"] == key), None)
        if view and view["count"] is not None:
            counts.append({"label": label, "value": view["count"]})
    return {"category": category, "category_label": CATEGORIES.get(category, "첨부 기록"), "views": views,
            "description": m.get("hypothesis") or meta.get("purpose") or meta.get("hypothesis") or "",
            "question": source.get("question") or meta.get("question"), "counts": counts,
            "condition_measures": report_views.condition_measures(record) if category == "web_experiment_published" else None,
            "paired_material": paired, "parent_comparison": comparison, "parent_summary": parent_summary,
            "context_coverage": coverage, "metric_samples": samples,
            "notes": bounded(notes), "config": bounded(config), "stage": meta.get("stage"),
            "committed_verification": _committed_verification(record),
            "document_stats":document_stats,
            "processing_summary":{'documents':len(m.get('documents') or document_stats),'pages':sum(d['pages'] for d in document_stats) or None,
                'chunks':files.get('index/chunks.jsonl',{}).get('rows'),'vectors':files.get('index/vector_manifest.jsonl',{}).get('rows'),
                'dim':(m.get('index') or {}).get('dim')},
            "original_documents": [item["name"] for item in (m.get("source", {}).get("replay", {}).get("original") or [])],
            "original_document_details": document_views.original_documents(record),
            "documents": m.get("documents") or payload.get("documents") or [],
            "submission": {k: meta.get(k) for k in ("activated_at", "finished_at", "activated_by", "finished_by", "endpoint")} if category == "web_submission" else None}


def _page(rows, offset: int, limit: int, *, total: int | None = None, query: str = "") -> dict:
    items, count = [], 0
    query = query.casefold()
    for row in rows:
        if query and query not in json.dumps(row, ensure_ascii=False).casefold():
            continue
        if count >= offset and len(items) < limit:
            items.append(row)
        count += 1
        if total is not None and not query and len(items) == limit:
            count = total
            break
    return {"items": items, "total": count, "offset": offset, "limit": limit}


def _question(row: dict, *, complete: bool = False) -> dict:
    out = row.get("output") or {}
    if not isinstance(out, dict):
        out = {}
    answer = row.get("final_answer") or row.get("answer") or out.get("final_answer") or out.get("answer")
    if isinstance(answer, dict):
        answer = answer.get("text") or answer.get("answer") or answer.get("content")
    retrieved = out.get("retrieval") or row.get("retrieved") or []
    correct, reason = question_views.judgement(row)
    return {"answer_correct": correct, "grading_reason": reason, "question_id": row.get("question_id"), "run_id": row.get("run_id"), "question": row.get("question") or out.get("question"),
            "answer": answer, "reference_answer": row.get("reference_answer"), "first_gold_rank": row.get("first_gold_rank"),
            "has_gold": row.get("has_gold", False), "status": row.get("status", "error" if row.get("error") else "ok"),
            "error": row.get("error"), "latency_ms": row.get("latency_ms") or out.get("total_ms"),
            "validation_status": row.get("validation_status"), "retrieved": retrieved if complete else bounded(retrieved),
            "context": (out.get("context") or []) if complete else bounded(out.get("context") or []), "timings": out.get("stage_timings_ms") or {},
            "answerable": row.get("answerable"), "repeat": row.get("repeat", 0)}


@lru_cache(maxsize=4)
def _chunk_map(path: str) -> dict:
    return {row["chunk_id"]: row for row in iter_jsonl(path)}


@lru_cache(maxsize=16)
def _question_texts(path: str) -> dict:
    return {row.get("question_id"): row.get("question") for row in iter_jsonl(path)}


def _chunks(record: dict, payload: dict, offset: int, limit: int, query: str, level: str) -> dict:
    if "index/chunks.jsonl" in record["manifest"]["files"]:
        path = store.file_path(record["record_id"], "index/chunks.jsonl")
        return page_jsonl(path, offset, limit, query=query, level=level)
    rows = payload.get("rows", [])
    if level:
        return _page((row for row in rows if row.get("level") == level), offset, limit, query=query)
    return _page(rows, offset, limit, total=len(rows), query=query)


def _empty_page(**metadata: Any) -> dict:
    return {"items": [], "total": 0, **metadata}


def _record_chunks(record: dict) -> dict | None:
    if "index/chunks.jsonl" in record["manifest"]["files"]:
        return _chunk_map(str(store.file_path(record["record_id"], "index/chunks.jsonl")))
    return None


def _finish_evidence_page(record: dict, result: dict, summary_fields: tuple[str, ...],
                          merge_chunks: Callable[[dict, dict], None]) -> dict:
    items = result["items"]
    if summary_fields:
        result["items"] = [{key: row.get(key) for key in summary_fields} for row in items]
    elif items and (chunks := _record_chunks(record)) is not None:
        for row in items:
            merge_chunks(row, chunks)
    return result


def _merge_question_chunks(question: dict, chunks: dict) -> None:
    question["retrieved"] = [{**chunks.get(row.get("chunk_id"), {}), **row} for row in question["retrieved"]]


def _questions(record: dict, offset: int, limit: int, query: str, complete: bool, summary_only: bool,
               question_id: str = "", repeat: int = 0, positions: list[int] | None = None) -> dict:
    if "results.jsonl" not in record["manifest"]["files"]:
        return _empty_page(offset=offset, limit=limit)
    path = store.file_path(record["record_id"], "results.jsonl")
    if positions is not None:
        page = positions[offset:offset + (1 if complete else limit)]
        result = {"items": selected_rows(path, page), "offset": offset, "limit": limit, "total": len(positions)}
    elif question_id:
        position = question_views.positions(str(path)).get((question_id, repeat))
        items = [] if position is None or offset else page_jsonl(path, position, 1)["items"]
        result = {"items": items, "offset": offset, "limit": limit, "total": int(position is not None),
                  "source_offset": position}
    else:
        result = page_jsonl(path, offset, 1 if complete else limit, query=query)
    raw_rows = result["items"]
    result["items"] = [_question(row, complete=complete) for row in raw_rows]
    if complete:
        prompt = "stages/prompt_construction.jsonl"
        for item, raw in zip(result["items"], raw_rows):
            output = raw.get("output")
            item["citation_labels"] = output.get("labels", {}) if isinstance(output, dict) else {}
            if item.get("answer") and not item["citation_labels"] and prompt in record["manifest"]["files"]:
                labels = question_views.prompt_labels(str(store.file_path(record["record_id"], prompt)))
                item["citation_labels"] = labels.get((item["question_id"], item["repeat"] or 0), {})
    fields = ("answer_correct", "grading_reason", "question_id", "run_id", "question", "first_gold_rank", "has_gold", "status", "error", "answerable", "repeat")
    return _finish_evidence_page(record, result, fields if summary_only and not complete else (), _merge_question_chunks)


def _is_stage_file(path: str) -> bool:
    return path.startswith("stages/") or path in {"stages.jsonl", "index/build_trace.jsonl"}


def _stage_questions(record: dict) -> dict:
    questions = {}
    files = record["manifest"]["files"]
    if "dataset.jsonl" in files:
        questions.update(_question_texts(str(store.file_path(record["record_id"], "dataset.jsonl"))))
    if "results.jsonl" in files:
        # A migrated dataset may assign different IDs from those retained in the run.
        recorded = _question_texts(str(store.file_path(record["record_id"], "results.jsonl")))
        questions.update((key, text) for key, text in recorded.items() if key and text)
    return questions


def _with_chunk_text(value: Any, chunks: dict) -> Any:
    if isinstance(value, list):
        return [_with_chunk_text(item, chunks) for item in value]
    if isinstance(value, dict):
        resolved = {key: _with_chunk_text(item, chunks) for key, item in value.items()}
        if value.get("chunk_id"):
            return {**chunks.get(value["chunk_id"], {}), **resolved}
        return resolved
    return value


def _merge_stage_chunks(row: dict, chunks: dict) -> None:
    if row.get("stage") is None:
        row["input"] = _with_chunk_text(row.get("input"), chunks)
        row["output"] = _with_chunk_text(row.get("output"), chunks)


def _stage_sources(record: dict) -> dict:
    sources = {name: record for name in record["manifest"]["files"] if _is_stage_file(name)}
    evidence = _build_evidence(record)
    if evidence:
        processing = "stages/document_processing.jsonl"
        sources.pop("index/build_trace.jsonl", None)
        sources.pop(processing, None)
        sources = {processing: evidence, **sources}
    return sources


def _stages(record: dict, path: str, offset: int, limit: int, query: str, complete: bool, summary_only: bool) -> dict:
    sources = _stage_sources(record)
    choices = list(sources)
    path = path if path in choices else next(iter(choices), "")
    if complete:
        limit = 1
    if not path:
        return _empty_page(offset=offset, limit=limit, complete=complete, path=path, choices=[])
    questions = _stage_questions(record)
    matching = tuple(key for key, text in questions.items() if key and query and query.casefold() in (text or "").casefold())
    result = page_jsonl(store.file_path(sources[path]["record_id"], path), offset, limit,
                        query=query, extra_question_ids=matching)
    for row in result["items"]:
        row["question"] = questions.get(row.get("question_id")) or row.get("question")
    fields = ("question_id", "question", "stage", "operator", "status", "duration_ms", "error")
    _finish_evidence_page(record, result, fields if summary_only and not complete else (), _merge_stage_chunks)

    catalog = []
    for name in choices:
        owner = sources[name]
        rows = owner["manifest"]["files"][name].get("rows")
        if rows is None:
            rows = count_rows(store.file_path(owner["record_id"], name))
        catalog.append({"path": name, "rows": rows or 0})
    if not complete:
        result["items"] = bounded(result["items"])
    return {**result, "complete": complete, "path": path, "choices": catalog}


def _report_catalog(files: dict) -> list[dict]:
    paths = [path for path in files if path.startswith("files/")]
    featured = ("summary", "report", "paired_metrics", "completed_")
    catalog = []
    for path in sorted(paths, key=lambda name: (not any(part in name for part in featured), name)):
        category = report_views.material_category(path)
        catalog.append({"path": path, "label": report_views.material_label(path), "category": category,
                        "category_label": report_views.SECTIONS[category], "bytes": files[path]["bytes"],
                        "rows": files[path].get("rows")})
    return catalog


def _report_data(record: dict, path: str, offset: int, limit: int, query: str,
                 independent: bool, node: str, complete: bool) -> dict:
    record_id = record["record_id"]
    if path.endswith(".jsonl"):
        result = page_jsonl(store.file_path(record_id, path), offset, limit, query=query)
        paired = result["items"] and all(k in result["items"][0] for k in ("previous", "new", "question"))
        result["kind"] = "paired_questions" if paired else "table"
    elif path.endswith(".csv"):
        with store.file_path(record_id, path).open(encoding="utf-8-sig", newline="") as stream:
            return _page(csv.DictReader(stream), offset, limit, query=query)
    elif path.endswith(".json"):
        if independent:
            return report_views.material_view(str(store.file_path(record_id, path)), node, offset, limit, query, complete=complete)
        data = store.read_json(record, path)
        result = _page(data, offset, limit) if isinstance(data, list) else report_views.project(path, data)
        if result.get("kind") == "generic":
            result["data"] = bounded(result["data"])
    else:
        return {"text": store.read_text(record_id, path)["text"]}
    if not independent and "items" in result:
        result["items"] = bounded(result["items"])
    return result


def _reports(record: dict, path: str, offset: int, limit: int, query: str,
             node: str, complete: bool, summary_only: bool, include_catalog: bool) -> dict:
    manifest = record["manifest"]
    independent = manifest.get("source", {}).get("kind") == "web_experiment_published"
    study = report_views.study_overview(record) if independent else None
    catalog = _report_catalog(manifest["files"])
    if independent and not path:
        return {"kind": "study_overview", "study": study, "choices": catalog, "path": ""}
    if not catalog:
        return _empty_page(choices=[])
    if not any(entry["path"] == path for entry in catalog):
        path = catalog[0]["path"]
    result = _report_data(record, path, offset, limit, query, independent, node, complete)
    if independent and summary_only and "items" in result:
        result["items"] = [report_views.row_summary(row, i) for i, row in enumerate(result["items"], offset)]
        result["summary_only"] = True
    return {**result, "path": path, **({"choices": catalog, "study": study} if include_catalog else {})}


def _map(record, baseline):
    prior = question_map.sources(store.get_record(baseline)) if baseline else None
    return question_map.snapshot(question_map.sources(record), prior)


def _filtered_positions(record, facet, value, stage, baseline, query):
    query = query.casefold()
    data = _map(record, baseline)
    if facet in {"retained", "loss", "stage_loss", "stage_rank", "evidence_rank", "stage_band", "evidence_band"}:
        selected = pipeline_views.selected_positions(pipeline_views.sources(record), stage, facet, value)
        items = (r for r in data["items"] if r["position"] in selected)
    elif facet in data["counts"]:
        items = (r for r in data["items"] if r[facet] == value)
    else:
        raise ValueError("지원하지 않는 문항 필터입니다.")
    return [r["position"] for r in items
            if not query or query in f"{r['question_id']} {r['question']}".casefold()]


def content(record_id: str, view: str, *, path: str = "", offset: int = 0, limit: int = 20,
            query: str = "", document: str = "", page: int = 1, pdf_page: int | None = None,
            level: str = "", complete: bool = False, summary_only: bool = False, node: str = "", include_catalog: bool = True,
            run_index: int = 0, collection: str = "", group: str = "", change: str = "",
            question_id: str = "", repeat: int = 0, baseline: str = "", facet: str = "", value: str = "",
            basis: str = "gold") -> dict:
    if view in {"question_map", "question_flow", "pipeline", "questions"}:
        record = store.get_record(record_id)
        if view == "question_map":
            return _map(record, baseline)
        if view == "question_flow":
            return pipeline_views.detail(pipeline_views.sources(record), (question_id, repeat), basis)
        if view == "pipeline":
            return pipeline_views.aggregate(pipeline_views.sources(record))[0]
        positions = _filtered_positions(record, facet, value, path, baseline, query) if facet and not question_id else None
        return _questions(record, offset, limit, query, complete, summary_only, question_id, repeat, positions)
    record, _, config, payload = _context(record_id)
    if view == "settings":
        from app.records.settings_views import settings
        return settings(record, config, _stage_sources(record), baseline)
    if view == "documents":
        return document_views.documents(record, payload, document, page, pdf_page)
    if view == "chunks":
        return _chunks(record, payload, offset, limit, query, level)
    if view in ("work_runs", "work_items"):
        source = str(store.file_path(record_id, "outputs.jsonl"))
        if view == "work_runs":
            choices = work_views.runs(source)
            return {"items": choices, "total": len(choices)}
        return work_views.items(source, run_index, collection, offset, limit)
    if view == "paired_questions":
        if not path.startswith("files/") or not path.endswith(".jsonl") or path not in record["manifest"]["files"]:
            raise ValueError("이 기록에 등록된 문항별 전후 자료를 선택하세요.")
        source = store.file_path(record_id, path)
        if not report_views.has_pairs(str(source)):
            raise ValueError("이 자료에는 문항별 전후 비교가 없습니다.")
        return report_views.paired_page(source, offset, limit, query, group, change)
    if view == "work":
        latest = {row["stage"]: row for row in store.iter_rows(record, "outputs.jsonl")}
        return {"items": bounded(list(latest.values())), "total": len(latest)}
    if view == "stages":
        return _stages(record, path, offset, limit, query, complete, summary_only)
    if view == "reports":
        return _reports(record, path, offset, limit, query, node, complete, summary_only, include_catalog)
    if view == "config":
        return {"config": bounded(config)}
    raise ValueError("지원하지 않는 보기입니다.")
