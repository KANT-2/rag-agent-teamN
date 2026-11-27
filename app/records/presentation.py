"""Read-only, bounded page models derived exclusively from committed record files."""
from __future__ import annotations

import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.records import store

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


@lru_cache(maxsize=4)
def _json(path: str) -> Any:
    with Path(path).open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def _read(record: dict, name: str, default=None):
    if name not in record["manifest"]["files"]:
        return default
    path = store.file_path(record["record_id"], name)
    return _json(str(path))


def _rows(record: dict, name: str):
    if name not in record["manifest"]["files"]:
        return
    with store.file_path(record["record_id"], name).open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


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
    metadata = next((_read(record, p) for p in ("lab_run.json", "work.json", "submission.json", "experiment.json") if p in files), {})
    config = _read(record, "config.json", {})
    if "config.yaml" in files:
        config = yaml.safe_load(store.file_path(record_id, "config.yaml").read_text()) or {}
    if not config:
        config = metadata.get("state", {}).get("base") or metadata.get("inputs", {}).get("settings") or metadata.get("config") or {}
    return record, metadata, config, metadata.get("payload") or {}


def _committed_verification(record):
    from app.records.report_views import verification
    for path in ('files/feature_branch_reproduction.json','files/paired_report.json','files/reproduction.json'):
        data=_read(record,path)
        if isinstance(data,dict):
            proof=verification(data)
            if proof.get('commit'):
                return {**proof,'path':path}
    return None

def _document_stats(record):
    replay=record.get('manifest',{}).get('source',{}).get('replay',{})
    ref=replay.get('parsed_pages')
    if not ref:return []
    key=next((key for key,value in replay['files'].items() if value==ref),None)
    data=_read(record,key,{}) if key else {}
    pages=data.get('pages',[]) if isinstance(data,dict) else data
    stats={}
    for page in pages:
        name=page['source_file']
        item=stats.setdefault(name,{'source_file':name,'pages':0,'blocks':0,'tables':0,'headings':0})
        item['pages']+=1
        item['blocks']+=len(page.get('blocks',[]))
        item['tables']+=sum(b.get('kind')=='table_row' for b in page.get('blocks',[]))
        item['headings']+=sum(b.get('kind')=='heading' for b in page.get('blocks',[]))
    return list(stats.values())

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
    if any(p.startswith("stages/") or p in {"stages.jsonl", "index/build_trace.jsonl"} for p in files):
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
    document_stats=_document_stats(record)
    counts = []
    for key, label in [("documents", "문서"), ("chunks", "청크"), ("questions", "문항"), ("work", "단계 실행")]:
        view = next((v for v in views if v["key"] == key), None)
        if view and view["count"] is not None:
            counts.append({"label": label, "value": view["count"]})
    return {"category": category, "category_label": CATEGORIES.get(category, "첨부 기록"), "views": views,
            "description": m.get("hypothesis") or meta.get("purpose") or meta.get("hypothesis") or "",
            "question": source.get("question") or meta.get("question"), "counts": counts,
            "notes": bounded(notes), "config": bounded(config), "stage": meta.get("stage"),
            "committed_verification": _committed_verification(record),
            "document_stats":document_stats,
            "processing_summary":{'documents':len(m.get('documents') or document_stats),'pages':sum(d['pages'] for d in document_stats) or None,
                'chunks':files.get('index/chunks.jsonl',{}).get('rows'),'vectors':files.get('index/vector_manifest.jsonl',{}).get('rows'),
                'dim':(m.get('index') or {}).get('dim')},
            "original_documents": [item["name"] for item in (m.get("source", {}).get("replay", {}).get("original") or [])],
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


def _question(row: dict) -> dict:
    out = row.get("output") or {}
    if not isinstance(out, dict):
        out = {}
    answer = row.get("final_answer") or row.get("answer") or out.get("final_answer") or out.get("answer")
    if isinstance(answer, dict):
        answer = answer.get("text") or answer.get("answer") or answer.get("content")
    retrieved = out.get("retrieval") or row.get("retrieved") or []
    return {"question_id": row.get("question_id"), "run_id": row.get("run_id"), "question": row.get("question") or out.get("question"),
            "answer": answer, "reference_answer": row.get("reference_answer"), "first_gold_rank": row.get("first_gold_rank"),
            "has_gold": row.get("has_gold", False), "status": row.get("status", "error" if row.get("error") else "ok"),
            "error": row.get("error"), "latency_ms": row.get("latency_ms") or out.get("total_ms"),
            "validation_status": row.get("validation_status"), "retrieved": bounded(retrieved),
            "context": bounded(out.get("context") or []), "timings": out.get("stage_timings_ms") or {},
            "answerable": row.get("answerable"), "repeat": row.get("repeat", 0)}


@lru_cache(maxsize=4)
def _chunk_map(path: str) -> dict:
    with open(path, encoding='utf-8') as stream:
        return {row['chunk_id']: row for row in (json.loads(line) for line in stream if line.strip())}


def content(record_id: str, view: str, *, path: str = "", offset: int = 0, limit: int = 20,
            query: str = "", document: str = "", page: int = 1, pdf_page: int | None = None,
            level: str = "", complete: bool = False) -> dict:
    record, meta, config, payload = _context(record_id)
    files = record["manifest"]["files"]
    if view == "documents":
        from app.replays.store import graph
        replay = graph(record)
        ref = replay.get('parsed_pages') if replay else None
        if ref:
            key = next((name for name, value in replay['files'].items() if value == ref), None)
            source = _read(record, key, {}) if key else {}
            rows = source.get('pages', []) if isinstance(source, dict) else source
            names = list(dict.fromkeys(r['source_file'] for r in rows))
            if document and document not in names:
                from sqlalchemy.exc import NoResultFound
                raise NoResultFound('이 실험의 파싱 결과에 해당 문서가 없습니다.')
            selected_name = document if document in names else names[0] if names else ''
            pages_for_doc = sorted((r for r in rows if r['source_file'] == selected_name), key=lambda r:r['pdf_page'])
            selected = max(0, min(page - 1, len(pages_for_doc) - 1))
            if pdf_page is not None:
                selected = next((i for i,r in enumerate(pages_for_doc) if r['pdf_page'] == pdf_page), -1)
            item = dict(pages_for_doc[selected]) if pages_for_doc and selected >= 0 else {}
            original = next((d for d in replay.get('original',[]) if d['name'] == selected_name), {})
            last_page = original.get('page_count') or original.get('pages') or max((r['pdf_page'] for r in pages_for_doc), default=0)
            if item.get('blocks'):
                from app.core.parsing.structured import render_blocks
                from app.schemas.models import ContentBlock
                item['text'] = render_blocks([ContentBlock.model_validate(b) for b in item['blocks']])
            return {'documents': [{'source_file':name, 'pages':sum(r['source_file']==name for r in rows)} for name in names],
                    'navigation':[{'page':i+1,'pdf_page':r['pdf_page'],'role':r.get('page_role') or 'body','title':(r.get('section_path') or [''])[ -1]} for i,r in enumerate(pages_for_doc)],
                    'document':selected_name, 'page': selected + 1 if selected >= 0 else None,
                    'pages':len(pages_for_doc), 'pdf_pages_max':last_page,
                    'item':{k:item.get(k) for k in ('source_file','pdf_page','printed_page','page_role','section_path','text','blocks')},
                    'source':'committed_parse', 'asset_id':ref['id']}
        docs = list(_rows(record, "index/docs.jsonl")) if "index/docs.jsonl" in files else payload.get("documents", [])
        if document and not any(d.get('source_file') == document for d in docs):
            from sqlalchemy.exc import NoResultFound
            raise NoResultFound('이 실험의 파싱 결과에 해당 문서가 없습니다.')
        doc = next((d for d in docs if d.get("source_file") == document), docs[0] if docs else {})
        if "index/docs.jsonl" in files:
            starts = sorted(((int(k), int(v)) for k, v in doc.get("page_starts", {1: 0}).items()))
            pages = len(starts)
            selected = max(0, min(page - 1, pages - 1))
            if pdf_page is not None:
                selected = next((i for i,(physical,_) in enumerate(starts) if physical == pdf_page), -1)
            text = doc.get("text", "")
            start = starts[selected][1] if starts and selected >= 0 else 0
            end = starts[selected + 1][1] if selected >= 0 and selected + 1 < pages else len(text)
            item = ({"text": text[start:end], "pdf_page": starts[selected][0],
                     "printed_page": doc.get("page_labels", {}).get(str(starts[selected][0]))}
                    if starts and selected >= 0 else {})
        else:
            rows = [r for r in payload.get("rows", []) if r.get("source_file") == doc.get("source_file")]
            pages = len(rows)
            item = (next((r for r in rows if r.get('pdf_page') == pdf_page), {}) if pdf_page is not None
                    else rows[max(0, min(page - 1, pages - 1))] if rows else {})
        return {"documents": [{"source_file": d.get("source_file"), "title": d.get("title"),
                "pages": d.get("page_count") or len(d.get("page_starts", {})), "characters": len(d.get("text", ""))} for d in docs],
                "document": doc.get("source_file"), "page": page, "pages": pages,
                "pdf_pages_max": doc.get('page_count') or max((int(n) for n in doc.get('page_starts',{})), default=pages),
                "item": item}
    if view == "chunks":
        rows = _rows(record, "index/chunks.jsonl") if "index/chunks.jsonl" in files else iter(payload.get("rows", []))
        total = files.get("index/chunks.jsonl", {}).get("rows") or len(payload.get("rows", []))
        if level:
            rows = (row for row in rows if row.get('level') == level)
        return _page(rows, offset, limit, total=None if level else total, query=query)
    if view == "questions":
        result = _page((_question(r) for r in _rows(record, "results.jsonl")), offset, limit,
                       total=files.get("results.jsonl", {}).get("rows", 0), query=query)
        if 'index/chunks.jsonl' in files:
            chunks = _chunk_map(str(store.file_path(record_id, 'index/chunks.jsonl')))
            for question in result['items']:
                question['retrieved'] = [{**chunks.get(row.get('chunk_id'), {}), **row} for row in question['retrieved']]
        return result
    if view == "work":
        latest = {}
        for row in _rows(record, "outputs.jsonl"):
            latest[row["stage"]] = row
        return {"items": bounded(list(latest.values())), "total": len(latest)}
    if view == "stages":
        if complete:
            limit=1
        choices = [p for p in files if p.startswith("stages/") or p in {"stages.jsonl", "index/build_trace.jsonl"}]
        evidence = _build_evidence(record)
        if evidence:
            choices = ['stages/document_processing.jsonl'] + [p for p in choices if p != 'index/build_trace.jsonl']
        path = path if path in choices else choices[0] if choices else ''
        source_record = evidence if evidence and path == 'stages/document_processing.jsonl' else record
        source_files = source_record['manifest']['files']
        result = _page(_rows(source_record, path), offset, limit, total=source_files.get(path, {}).get("rows", 0), query=query)
        if 'index/chunks.jsonl' in files:
            chunks = _chunk_map(str(store.file_path(record_id,'index/chunks.jsonl')))
            def hydrate(value):
                if isinstance(value,list):return [hydrate(v) for v in value]
                if isinstance(value,dict):
                    resolved={k:hydrate(v) for k,v in value.items()}
                    return {**chunks.get(value.get('chunk_id'),{}),**resolved} if value.get('chunk_id') else resolved
                return value
            for row in result['items']:
                if row.get('stage') is None:
                    row['input']=hydrate(row.get('input'))
                    row['output']=hydrate(row.get('output'))
        if 'dataset.jsonl' in files:
            questions = {item.get('question_id'):item.get('question') for item in _rows(record,'dataset.jsonl')}
            for row in result['items']:
                if row.get('question_id') in questions:
                    row['question'] = questions[row['question_id']]
        from app.records.files import count_rows
        for choice in choices:
            entry = (evidence['manifest']['files'] if evidence and choice == 'stages/document_processing.jsonl' else files)[choice]
            if entry.get('rows') is None:
                entry['rows'] = count_rows(store.file_path((evidence or record)['record_id'] if choice == 'stages/document_processing.jsonl' else record_id, choice))
        return {**result, "items": result["items"] if complete else bounded(result["items"]), "complete":complete,"path": path,
                "choices": [{"path": p, "rows": (evidence['manifest']['files'] if evidence and p == 'stages/document_processing.jsonl' else files)[p].get("rows") or 0} for p in choices]}
    if view == "reports":
        from app.records.report_views import label as report_label
        choices = [p for p in files if p.startswith("files/")]
        choices.sort(key=lambda p: (not any(s in p for s in ("summary", "report", "paired_metrics", "completed_")), p))
        path = path if path in choices else choices[0] if choices else ""
        if not path:
            return {"items": [], "total": 0, "choices": []}
        entry = files[path]
        if path.endswith(".jsonl"):
            result = _page(_rows(record, path), offset, limit, total=entry.get("rows", 0), query=query)
            result['kind']='paired_questions' if result['items'] and all(k in result['items'][0] for k in ('previous','new','question')) else 'table'
            result["items"] = bounded(result["items"])
        elif path.endswith(".csv"):
            with store.file_path(record_id, path).open(encoding="utf-8-sig", newline="") as stream:
                result = _page(csv.DictReader(stream), offset, limit, query=query)
        elif path.endswith(".json"):
            data = _read(record, path)
            from app.records.report_views import project
            result = _page(iter(data), offset, limit) if isinstance(data, list) else project(path,data)
            if result.get('kind') == 'generic':result['data']=bounded(result['data'])
            if "items" in result:
                result["items"] = bounded(result["items"])
        else:
            result = {"text": store.read_text(record_id, path)["text"]}
        return {**result, "path": path, "choices": [{"path": p, "label": report_label(p), "bytes": files[p]["bytes"], "rows": files[p].get("rows")} for p in choices]}
    if view == "config":
        return {"config": bounded(config)}
    raise ValueError("지원하지 않는 보기입니다.")
