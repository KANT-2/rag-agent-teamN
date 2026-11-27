"""Document page models and verified original PDF references for a committed record."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from threading import RLock
from urllib.parse import urlencode

from sqlalchemy.exc import NoResultFound

from app.records import store
from app.replays.store import graph

_original_lock = RLock()


@lru_cache(maxsize=32)
def _parsed_source_claims(path: str) -> tuple:
    pages = _page_rows(store.read_blob_json(path))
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
        key = _parsed_file(replay.get("files", {}), ref)
        if key:
            path = str(store.file_path(record['record_id'], key))
            for name, digest in _parsed_source_claims(path):
                claim(name, digest, 'parse_provenance')
    if 'index/build_trace.jsonl' in manifest['files']:
        for name, digest in _trace_source_claims(str(store.file_path(record['record_id'], 'index/build_trace.jsonl'))):
            claim(name, digest, 'index_trace')
    if 'index/manifest.json' in manifest['files']:
        for document in (store.read_json(record, 'index/manifest.json', {}) or {}).get('documents', []):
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
    record = store.get_record(record_id)
    metadata, path = _original_document(record, document, _original_specs(record).get(document))
    if path is None:
        raise NoResultFound(metadata['reason'])
    return metadata, path


def _parsed_file(files: dict, ref: dict) -> str | None:
    return next((name for name, value in files.items() if value == ref), None)


def _page_rows(data: dict | list) -> list[dict]:
    return data.get("pages", []) if isinstance(data, dict) else data


def _parsed_pages(record: dict, replay: dict) -> list[dict]:
    name = _parsed_file(replay["files"], replay["parsed_pages"])
    return _page_rows(store.read_json(record, name, {})) if name else []


def document_stats(record: dict) -> list[dict]:
    replay = graph(record)
    if not replay or not replay.get("parsed_pages"):
        return []
    stats = {}
    for page in _parsed_pages(record, replay):
        name = page["source_file"]
        item = stats.setdefault(name, {"source_file": name, "pages": 0, "blocks": 0, "tables": 0, "headings": 0})
        blocks = page.get("blocks", [])
        item["pages"] += 1
        item["blocks"] += len(blocks)
        item["tables"] += sum(b.get("kind") == "table_row" for b in blocks)
        item["headings"] += sum(b.get("kind") == "heading" for b in blocks)
    return list(stats.values())


def _page_index(numbers: list[int], page: int, pdf_page: int | None) -> int:
    if pdf_page is None:
        return max(0, min(page - 1, len(numbers) - 1))
    return next((i for i, number in enumerate(numbers) if number == pdf_page), -1)


def _check_document(document: str, names: Iterable[str | None]) -> None:
    if document and document not in names:
        raise NoResultFound("이 실험의 파싱 결과에 해당 문서가 없습니다.")


def _original_metadata(record: dict, name: str) -> dict:
    metadata, _ = _original_document(record, name, _original_specs(record).get(name))
    return metadata


def _committed_document(record: dict, replay: dict, document: str, page: int, pdf_page: int | None) -> dict:
    rows = _parsed_pages(record, replay)
    counts = Counter(row["source_file"] for row in rows)
    _check_document(document, counts)
    name = document if document in counts else next(iter(counts), "")
    pages = sorted((row for row in rows if row["source_file"] == name), key=lambda row: row["pdf_page"])
    numbers = [row["pdf_page"] for row in pages]
    index = _page_index(numbers, page, pdf_page)
    item = dict(pages[index]) if pages and index >= 0 else {}
    original = _original_metadata(record, name)
    if item.get("blocks"):
        from app.core.parsing.structured import render_blocks
        from app.schemas.models import ContentBlock
        item["text"] = render_blocks([ContentBlock.model_validate(block) for block in item["blocks"]])
    fields = ("source_file", "pdf_page", "printed_page", "page_role", "section_path", "text", "blocks")
    return {
        "documents": [{"source_file": filename, "pages": count} for filename, count in counts.items()],
        "navigation": [{"page": i, "pdf_page": row["pdf_page"], "role": row.get("page_role") or "body",
                        "title": (row.get("section_path") or [""])[-1]} for i, row in enumerate(pages, 1)],
        "document": name, "page": index + 1 if index >= 0 else None, "pages": len(pages),
        "pdf_pages_max": original.get("pages") or max(numbers, default=0), "original": original,
        "item": {key: item.get(key) for key in fields},
        "source": "committed_parse", "asset_id": replay["parsed_pages"]["id"],
    }


def _indexed_page(doc: dict, page: int, pdf_page: int | None) -> tuple[int, dict]:
    starts = sorted((int(number), int(offset)) for number, offset in doc.get("page_starts", {1: 0}).items())
    index = _page_index([number for number, _ in starts], page, pdf_page)
    if not starts or index < 0:
        return len(starts), {}
    number, start = starts[index]
    text = doc.get("text", "")
    end = starts[index + 1][1] if index + 1 < len(starts) else len(text)
    return len(starts), {"text": text[start:end], "pdf_page": number,
                         "printed_page": doc.get("page_labels", {}).get(str(number))}


def documents(record: dict, payload: dict, document: str, page: int, pdf_page: int | None) -> dict:
    replay = graph(record)
    if replay and replay.get("parsed_pages"):
        return _committed_document(record, replay, document, page, pdf_page)

    indexed = "index/docs.jsonl" in record["manifest"]["files"]
    docs = list(store.iter_rows(record, "index/docs.jsonl")) if indexed else payload.get("documents", [])
    _check_document(document, (d.get("source_file") for d in docs))
    doc = next((d for d in docs if d.get("source_file") == document), docs[0] if docs else {})
    if indexed:
        pages, item = _indexed_page(doc, page, pdf_page)
    else:
        rows = [r for r in payload.get("rows", []) if r.get("source_file") == doc.get("source_file")]
        pages = len(rows)
        if pdf_page is None:
            item = rows[max(0, min(page - 1, pages - 1))] if rows else {}
        else:
            item = next((r for r in rows if r.get("pdf_page") == pdf_page), {})
    original = _original_metadata(record, doc.get("source_file") or document)
    return {
        "documents": [{"source_file": d.get("source_file"), "title": d.get("title"),
                       "pages": d.get("page_count") or len(d.get("page_starts", {})),
                       "characters": len(d.get("text", ""))} for d in docs],
        "document": doc.get("source_file"), "page": page, "pages": pages,
        "pdf_pages_max": original.get("pages") or doc.get("page_count")
                         or max((int(n) for n in doc.get("page_starts", {})), default=pages),
        "original": original, "item": item,
    }
