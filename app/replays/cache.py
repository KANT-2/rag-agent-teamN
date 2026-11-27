"""Restore committed vectors into Qdrant once. No parsing or embedding on replay."""
from __future__ import annotations
import hashlib
import json
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from app.replays.assets import encode
from app.replays.store import graph
from app.records import store
from app.storage import db
from app.storage.models import VectorCachePin, IndexVersionRecord
from app.schemas.models import utcnow


def cache_key(record: dict) -> str:
    replay = graph(record)
    if not replay or not replay.get('vector') or not replay.get('chuck'):
        raise ValueError('저장된 청크와 벡터가 있는 replay가 필요합니다.')
    identity = {k: replay.get(k) for k in ('parse', 'chuck', 'vector')}
    identity['mapping'] = replay['files'].get('index/vector_manifest.jsonl')
    identity['indexes'] = replay['settings'].get('indexes')
    return 'idx_' + hashlib.sha256(encode(identity)).hexdigest()[:32]


def pin(index_version: str, kind: str, reference_id: str):
    stmt = insert(VectorCachePin).values(index_version=index_version, kind=kind,
        reference_id=reference_id, created_at=utcnow().isoformat())
    db.execute(stmt.on_conflict_do_nothing())


def protected(index_version: str) -> bool:
    from app.storage.models import AgentSubmission
    return bool(db.scalar(select(VectorCachePin.index_version).where(VectorCachePin.index_version == index_version).limit(1))
        or db.scalar(select(AgentSubmission.submission_id).where(AgentSubmission.index_version == index_version).limit(1)))


def ensure(record_id: str, owner: str = 'replay', progress=lambda message: None) -> str:
    from app.storage.artifacts import _write
    from app.pipeline.index_store import ensure_vector_index
    record = store.get_record(record_id)
    version = cache_key(record)
    with db.operation_lock('replay_vectors', version) as acquired:
        if not acquired:
            raise RuntimeError('같은 벡터 자산을 캐시에 복원 중입니다. 잠시 후 다시 실행하세요.')
        ready = db.scalar(select(IndexVersionRecord.status).where(IndexVersionRecord.index_version == version))
        if ready != 'ready':
            progress('공유 청크·벡터를 실행 캐시에 연결')
            meta = json.loads(store.file_path(record_id, 'index/index_version.json').read_text())
            # Read and verify every file before exposing a ready index.
            payloads = {name.removeprefix('index/'): store.file_path(record_id, name).read_bytes()
                for name in record['manifest']['files'] if name.startswith('index/')
                and name not in ('index/index_version.json', 'index/build_trace.jsonl')}
            required = {'chunks.jsonl', 'repr.jsonl', 'vector_manifest.jsonl', 'vectors.npy', 'docs.jsonl', 'manifest.json'}
            if required - payloads.keys():
                raise ValueError('저장된 벡터 캐시 파일 누락: ' + ', '.join(sorted(required - payloads.keys())))
            with db.transaction():
                for name, data in payloads.items():
                    _write(f'indexes/{version}/{name}', data)
                db.add(IndexVersionRecord(index_version=version, dataset_version=meta['dataset_version'],
                    pipeline=meta['pipeline'], chunk_count=meta['chunk_count'], embedding_dim=meta['embedding_dim'],
                    status='ready', created_at=utcnow().isoformat(), created_by=owner,
                    git_commit_sha=meta.get('git_commit_sha')))
        progress('벡터 DB 캐시 확인·복원')
        ensure_vector_index(version)
    return version
