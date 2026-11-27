"""Read-only, bounded page models derived exclusively from committed record files."""
from __future__ import annotations

import csv
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import urlencode

import yaml

from app.records import store

CATEGORIES = {
    "web_experiment": "평가 실험", "server_experiment": "평가 실험",
    "web_experiment_published": "분석 보고서", "web_work": "단계별 작업",
    "web_lab_run": "문서 처리", "web_submission": "제출 이력",
    "web_run": "질의 실행", "research_catalog": "연구 자료",
}

_original_lock = RLock()


@lru_cache(maxsize=32)
def _parsed_source_claims(path: str) -> tuple:
    data = _json(path)
    pages = data.get('pages', []) if isinstance(data, dict) else data
    claims = {(page.get('source_file'), (page.get('provenance') or {}).get('source_sha256'))
              for page in pages if page.get('source_file')}
    return tuple(sorted(claims, key=lambda pair: (pair[0], pair[1] or '')))


@lru_cache(maxsize=64)
def _trace_source_claims(path: str) -> tuple:
    documents = []
    with open(path, encoding='utf-8-sig') as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            document = (row.get('output') or {}).get('document')
            if row.get('stage') == 'pdf_parsing' and isinstance(document, dict):
                documents.append((document.get('source_file'), document.get('sha256')))
    return tuple(documents)


def _original_specs(record: dict) -> dict:
    """Original identity must come from this record's immutable source evidence, never its filename alone."""
    manifest = record['manifest']
    replay = manifest.get('source', {}).get('replay') or {}
    specs = {}
    def claim(name, digest=None, proof=None):
        if not name:
            return
        spec = specs.setdefault(name, {'hashes': set(), 'proofs': set(), 'reference': None})
        if re.fullmatch(r'[0-9a-f]{64}', digest or ''):
            spec['hashes'].add(digest)
            if proof:
                spec['proofs'].add(proof)
    for document in manifest.get('documents') or []:
        claim(document['file'], document.get('sha256'), 'record_manifest')
    for original in replay.get('original') or []:
        claim(original['name'], original['asset']['id'], 'record_reference')
        specs[original['name']]['reference'] = original['asset']
    ref = replay.get('parsed_pages')
    if ref:
        key = next((key for key, value in replay.get('files', {}).items() if value == ref), None)
        if key:
            path = str(store.file_path(record['record_id'], key))
            for name, digest in _parsed_source_claims(path):
                claim(name, digest, 'parse_provenance')
    if 'index/build_trace.jsonl' in manifest['files']:
        for name, digest in _trace_source_claims(str(store.file_path(record['record_id'], 'index/build_trace.jsonl'))):
            claim(name, digest, 'index_trace')
    if 'index/manifest.json' in manifest['files']:
        for document in (_read(record, 'index/manifest.json', {}) or {}).get('documents', []):
            if isinstance(document, str):
                claim(document)
            elif isinstance(document, dict):
                claim(document.get('source_file') or document.get('file'), document.get('sha256'), 'index_manifest')
    return specs


@lru_cache(maxsize=256)
def _original_git_asset(repo_path: str, commit: str, digest: str) -> tuple[dict, str] | None:
    from app.records import gitrepo
    repo = Path(repo_path)
    path = f'experiment-data/original/{digest}.pdf'
    listing = gitrepo.text(['ls-tree', commit, '--', path], repo).strip()
    if not listing:
        return None
    meta, listed_path = listing.split('\t', 1)
    mode, kind, blob = meta.split()
    if kind != 'blob' or mode not in ('100644', '100755') or listed_path != path:
        return None
    content = gitrepo.read_blob(repo, blob)
    pointer = gitrepo.lfs_pointer(content)
    actual, size = pointer or (hashlib.sha256(content).hexdigest(), len(content))
    if actual != digest:
        return None
    return {'kind': 'original', 'id': digest, 'ext': 'pdf', 'bytes': size}, blob


@lru_cache(maxsize=16)
def _original_pdf_pages(path: str, digest: str) -> int:
    import pymupdf
    with open(path, 'rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise ValueError('원본 PDF의 내용이 기록된 SHA-256과 다릅니다.')
    with pymupdf.open(path) as document:
        return len(document)


def _original_document(record: dict, name: str, spec: dict | None) -> tuple[dict, Path | None]:
    from app.records import gitrepo
    from app.replays.store import asset_bytes
    metadata = {'source_file': name, 'available': False, 'pages': None, 'asset_id': None,
                'bytes': None, 'url': None, 'page_image_url': None, 'verified_by': [],
                'reason': '이 기록에는 원본 PDF를 확인할 출처 정보가 없습니다.'}
    if not spec or not spec['hashes']:
        return metadata, None
    if len(spec['hashes']) != 1:
        metadata['reason'] = '기록에 저장된 원본 PDF의 SHA-256 정보가 서로 다릅니다.'
        return metadata, None
    digest = next(iter(spec['hashes']))
    ref, blob = spec['reference'], None
    try:
        commit = record.get('git_commit')
        if commit:
            repo = gitrepo.mirror()
            committed = _original_git_asset(str(repo), commit, digest)
            if not committed:
                metadata['reason'] = '이 기록의 커밋에 해당 SHA-256의 원본 PDF가 없습니다.'
                return metadata, None
            ref, blob = committed
        elif not ref:
            metadata['reason'] = '원본 PDF를 확인할 공유 커밋이 없습니다.'
            return metadata, None
        with _original_lock:
            path = store.blob_path(digest)
            if not path.exists():
                if blob is None:
                    metadata['reason'] = '기록이 참조하는 원본 PDF를 읽을 수 없습니다.'
                    return metadata, None
                path = store._cache(digest, asset_bytes(repo, record['record_id'], ref, blob))
            pages = _original_pdf_pages(str(path), digest)
        if path.stat().st_size != ref['bytes']:
            raise ValueError('원본 PDF 크기가 공유 자산 정보와 다릅니다.')
    except (gitrepo.GitError, OSError, ValueError) as exc:
        metadata['reason'] = f'기록의 원본 PDF를 확인하지 못했습니다: {str(exc)[:300]}'
        return metadata, None
    query = urlencode({'document': name})
    metadata.update(available=True, pages=pages, asset_id=digest, bytes=ref['bytes'],
                    url=f'/api/replays/{record["record_id"]}/original?{query}',
                    page_image_url=f'/api/replays/{record["record_id"]}/page-image?{query}',
                    verified_by=sorted(spec['proofs']), reason=None)
    return metadata, path


def original_documents(record: dict) -> list[dict]:
    return [_original_document(record, name, spec)[0] for name, spec in _original_specs(record).items()]


def original_file(record_id: str, document: str) -> tuple[dict, Path]:
    from sqlalchemy.exc import NoResultFound
    record = store.get_record(record_id)
    metadata, path = _original_document(record, document, _original_specs(record).get(document))
    if path is None:
        raise NoResultFound(metadata['reason'])
    return metadata, path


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
            "original_document_details": original_documents(record),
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
    return {"question_id": row.get("question_id"), "run_id": row.get("run_id"), "question": row.get("question") or out.get("question"),
            "answer": answer, "reference_answer": row.get("reference_answer"), "first_gold_rank": row.get("first_gold_rank"),
            "has_gold": row.get("has_gold", False), "status": row.get("status", "error" if row.get("error") else "ok"),
            "error": row.get("error"), "latency_ms": row.get("latency_ms") or out.get("total_ms"),
            "validation_status": row.get("validation_status"), "retrieved": retrieved if complete else bounded(retrieved),
            "context": (out.get("context") or []) if complete else bounded(out.get("context") or []), "timings": out.get("stage_timings_ms") or {},
            "answerable": row.get("answerable"), "repeat": row.get("repeat", 0)}


@lru_cache(maxsize=4)
def _chunk_map(path: str) -> dict:
    with open(path, encoding='utf-8') as stream:
        return {row['chunk_id']: row for row in (json.loads(line) for line in stream if line.strip())}


@lru_cache(maxsize=16)
def _question_texts(path: str) -> dict:
    with open(path, encoding='utf-8-sig') as stream:
        return {row.get('question_id'): row.get('question')
                for row in (json.loads(line) for line in stream if line.strip())}


def content(record_id: str, view: str, *, path: str = "", offset: int = 0, limit: int = 20,
            query: str = "", document: str = "", page: int = 1, pdf_page: int | None = None,
            level: str = "", complete: bool = False, summary_only: bool = False, node: str = "", include_catalog: bool = True) -> dict:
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
            original, _ = _original_document(record, selected_name, _original_specs(record).get(selected_name))
            last_page = original.get('pages') or max((r['pdf_page'] for r in pages_for_doc), default=0)
            if item.get('blocks'):
                from app.core.parsing.structured import render_blocks
                from app.schemas.models import ContentBlock
                item['text'] = render_blocks([ContentBlock.model_validate(b) for b in item['blocks']])
            return {'documents': [{'source_file':name, 'pages':sum(r['source_file']==name for r in rows)} for name in names],
                    'navigation':[{'page':i+1,'pdf_page':r['pdf_page'],'role':r.get('page_role') or 'body','title':(r.get('section_path') or [''])[ -1]} for i,r in enumerate(pages_for_doc)],
                    'document':selected_name, 'page': selected + 1 if selected >= 0 else None,
                    'pages':len(pages_for_doc), 'pdf_pages_max':last_page,
                    'original':original,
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
        original, _ = _original_document(record, doc.get('source_file') or document, _original_specs(record).get(doc.get('source_file') or document))
        return {"documents": [{"source_file": d.get("source_file"), "title": d.get("title"),
                "pages": d.get("page_count") or len(d.get("page_starts", {})), "characters": len(d.get("text", ""))} for d in docs],
                "document": doc.get("source_file"), "page": page, "pages": pages,
                "pdf_pages_max": original.get('pages') or doc.get('page_count') or max((int(n) for n in doc.get('page_starts',{})), default=pages),
                "original":original,
                "item": item}
    if view == "chunks":
        if 'index/chunks.jsonl' in files:
            from app.records.paging import page_jsonl
            return page_jsonl(store.file_path(record_id,'index/chunks.jsonl'),offset,limit,query=query,level=level)
        rows = _rows(record, "index/chunks.jsonl") if "index/chunks.jsonl" in files else iter(payload.get("rows", []))
        total = files.get("index/chunks.jsonl", {}).get("rows") or len(payload.get("rows", []))
        if level:
            rows = (row for row in rows if row.get('level') == level)
        return _page(rows, offset, limit, total=None if level else total, query=query)
    if view == "questions":
        from app.records.paging import page_jsonl
        result = (page_jsonl(store.file_path(record_id,'results.jsonl'),offset,1 if complete else limit,query=query)
                  if 'results.jsonl' in files else {'items':[],'total':0,'offset':offset,'limit':limit})
        result['items']=[_question(row,complete=complete) for row in result['items']]
        if summary_only and not complete:
            fields=('question_id','run_id','question','first_gold_rank','has_gold','status','error','answerable','repeat')
            result['items']=[{key:row.get(key) for key in fields} for row in result['items']]
        elif 'index/chunks.jsonl' in files:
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
        questions = (_question_texts(str(store.file_path(record_id,'dataset.jsonl')))
                     if 'dataset.jsonl' in files else {})
        if 'results.jsonl' in files:
            # Some migrated question sets used q1… while the committed run retained its original IDs.
            recorded = _question_texts(str(store.file_path(record_id,'results.jsonl')))
            questions = {**questions, **{key:text for key,text in recorded.items() if key and text}}
        from app.records.paging import page_jsonl
        matching_questions = tuple(key for key,text in questions.items()
                                   if key and query and query.casefold() in (text or '').casefold())
        result = (page_jsonl(store.file_path(source_record['record_id'],path),offset,limit,query=query,
                             extra_question_ids=matching_questions) if path else
                  {'items':[],'total':0,'offset':offset,'limit':limit})
        for row in result['items']:
            row['question']=questions.get(row.get('question_id')) or row.get('question')
        if summary_only and not complete:
            fields=('question_id','question','stage','operator','status','duration_ms','error')
            result['items']=[{key: row.get(key) for key in fields} for row in result['items']]
        elif 'index/chunks.jsonl' in files:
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
        from app.records.files import count_rows
        for choice in choices:
            entry = (evidence['manifest']['files'] if evidence and choice == 'stages/document_processing.jsonl' else files)[choice]
            if entry.get('rows') is None:
                entry['rows'] = count_rows(store.file_path((evidence or record)['record_id'] if choice == 'stages/document_processing.jsonl' else record_id, choice))
        return {**result, "items": result["items"] if complete else bounded(result["items"]), "complete":complete,"path": path,
                "choices": [{"path": p, "rows": (evidence['manifest']['files'] if evidence and p == 'stages/document_processing.jsonl' else files)[p].get("rows") or 0} for p in choices]}
    if view == "reports":
        from app.records.report_views import material_label, material_category, SECTIONS, study_overview, material_view, row_summary
        independent = record['manifest'].get('source',{}).get('kind') == 'web_experiment_published'
        study = study_overview(record) if independent else None
        choices = [p for p in files if p.startswith("files/")]
        choices.sort(key=lambda p: (not any(s in p for s in ("summary", "report", "paired_metrics", "completed_")), p))
        catalog=[{"path":p,"label":material_label(p),"category":material_category(p),"category_label":SECTIONS[material_category(p)],"bytes":files[p]["bytes"],"rows":files[p].get("rows")} for p in choices]
        if independent and not path:
            return {'kind':'study_overview','study':study,'choices':catalog,'path':''}
        path = path if path in choices else choices[0] if choices else ""
        if not path:
            return {"items": [], "total": 0, "choices": []}
        entry = files[path]
        if path.endswith(".jsonl"):
            from app.records.paging import page_jsonl
            result = page_jsonl(store.file_path(record_id,path),offset,limit,query=query)
            result['kind']='paired_questions' if result['items'] and all(k in result['items'][0] for k in ('previous','new','question')) else 'table'
            result["items"] = result["items"] if independent else bounded(result["items"])
        elif path.endswith(".csv"):
            with store.file_path(record_id, path).open(encoding="utf-8-sig", newline="") as stream:
                result = _page(csv.DictReader(stream), offset, limit, query=query)
        elif path.endswith(".json"):
            data = None if independent else _read(record,path)
            from app.records.report_views import project
            result = material_view(str(store.file_path(record_id,path)),node,offset,limit,query,complete=complete) if independent else _page(iter(data), offset, limit) if isinstance(data, list) else project(path,data)
            if result.get('kind') == 'generic':result['data']=bounded(result['data'])
            if "items" in result:
                result["items"] = result["items"] if independent else bounded(result["items"])
        else:
            result = {"text": store.read_text(record_id, path)["text"]}
        if independent and summary_only and 'items' in result:
            result['items']=[row_summary(row,offset+i) for i,row in enumerate(result['items'])]
            result['summary_only']=True
        return {**result,"path":path,**({"choices":catalog,"study":study} if include_catalog else {})}
    if view == "config":
        return {"config": bounded(config)}
    raise ValueError("지원하지 않는 보기입니다.")
