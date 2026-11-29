"""Qdrant Vector Store 래퍼.

- 인덱스 버전 하나 = Qdrant 컬렉션 하나 (기존 인덱스를 덮어쓰지 않는다).
- 서버 모드 (QDRANT_URL 설정, Docker Compose) / 임베디드 모드 (artifacts/qdrant_local/<index_version>).
  임베디드 모드는 폴더 단위 파일 잠금이 있으므로 작업마다 열고 닫는다 (여러 프로세스 공유 가능).
- 검색 시 쿼리 벡터, 필터, top_k, exact 여부를 그대로 기록할 수 있도록 입력/출력을 단순한 dict 로 다룬다.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator

import numpy as np
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import UnexpectedResponse

from app.cancellation import bounded_timeout, checkpoint
from app.config import get_settings
from app.schemas.models import Chunk


class MissingCollection(RuntimeError):
    """현재 저장소에 이 인덱스의 검색 대상 컬렉션이 없다."""


@contextmanager
def client_for(index_version: str) -> Iterator[QdrantClient]:
    s = get_settings()
    if s.qdrant_url:
        c = QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key, timeout=bounded_timeout(60))
        try:
            yield c
        finally:
            c.close()
        return
    path = s.artifact_dir / "qdrant_local" / index_version
    path.mkdir(parents=True, exist_ok=True)
    last: Exception | None = None
    for _ in range(50):  # 다른 프로세스가 잠깐 쓰는 중이면 대기
        checkpoint()
        try:
            c = QdrantClient(path=str(path))
            break
        except (RuntimeError, BlockingIOError) as e:
            last = e
            time.sleep(bounded_timeout(0.2))
    else:
        raise RuntimeError(f"Qdrant 로컬 저장소 잠금 대기 실패: {last}")
    try:
        yield c
    finally:
        c.close()


def collection_name(index_version: str) -> str:
    return f"chunks_{index_version}"


def _restored_collection_name(index_version: str) -> str:
    return f"{collection_name(index_version)}_restored"


def create_and_upsert(index_version: str, chunks: list[Chunk], vectors: np.ndarray, index_names: list[str],
                      batch: int = 256) -> None:
    """chunks[i] 가 벡터 행 i. index_names[i] 는 그 행이 속한 인덱스 (여러 인덱스를 한 컬렉션에 담고 필터로 구분)."""
    name = collection_name(index_version)
    with client_for(index_version) as c:
        if c.collection_exists(name):
            raise RuntimeError(f"컬렉션 {name} 이 이미 존재합니다 (인덱스는 덮어쓰지 않습니다)")
        _write_collection(c, name, chunks, vectors, index_names, batch)


def _write_collection(c: QdrantClient, name: str, chunks: list[Chunk], vectors: np.ndarray, index_names: list[str],
                      batch: int = 256) -> None:
    if vectors.ndim != 2 or vectors.shape[0] != len(chunks) or not vectors.shape[1]:
        raise ValueError(f"컬렉션 {name}의 청크와 벡터가 일치하지 않습니다")
    c.create_collection(name, vectors_config=models.VectorParams(size=vectors.shape[1], distance=models.Distance.COSINE))
    if get_settings().qdrant_url:
        for field in ("applicable_models", "index", "chunk_id"):
            c.create_payload_index(name, field, models.PayloadSchemaType.KEYWORD)
    for i in range(0, len(chunks), batch):
        checkpoint()
        pts = [models.PointStruct(id=i + j, vector=vectors[i + j].tolist(),
                                  payload={"chunk_id": ch.chunk_id, "document_id": ch.document_id,
                                           "applicable_models": ch.applicable_models, "vector_row": i + j,
                                           "source_file": ch.source_file, "pdf_pages": ch.pdf_pages,
                                           "level": ch.level, "parent_id": ch.parent_id, "index": index_names[i + j]})
               for j, ch in enumerate(chunks[i:i + batch])]
        c.upsert(name, points=pts, wait=True)


def restore_if_missing(index_version: str,
                       load: Callable[[], tuple[list[Chunk], np.ndarray, list[str]]]) -> bool:
    """컬렉션이 없으면 load() 가 준 (청크, 벡터, 인덱스 이름)으로 다시 만든다.
    별칭은 모든 벡터 저장이 완료된 뒤 공개한다. 중단된 복원은 다음 시도에서 정리한다."""
    name = collection_name(index_version)
    with client_for(index_version) as c:
        if c.collection_exists(name):
            return False
        chunks, vectors, index_names = load()
        # Lexical-only replay indexes have representations for BM25 and a (0, 0) vector array.
        if not chunks and not index_names and vectors.shape == (0, 0):
            return False
        staging = _restored_collection_name(index_version)
        if c.collection_exists(staging):
            c.delete_collection(staging)
        _write_collection(c, staging, chunks, vectors, index_names)
        c.update_collection_aliases([
            models.CreateAliasOperation(create_alias=models.CreateAlias(collection_name=staging, alias_name=name))
        ])
        return True


def search(index_version: str, query_vector: np.ndarray, top_k: int, model_filter: list[str] | None = None,
           exact: bool = False, index: str | None = None, chunk_ids: list[str] | None = None
           ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """반환: ([{chunk_id, score, vector_row}], 실제 전송한 요청 요약).
    index: 여러 인덱스가 한 컬렉션에 있을 때 대상 인덱스. chunk_ids: 범위(앞 검색 단계 결과로 좁힘)."""
    must = []
    if model_filter:
        must.append(models.FieldCondition(key="applicable_models", match=models.MatchAny(any=model_filter)))
    if index:
        must.append(models.FieldCondition(key="index", match=models.MatchValue(value=index)))
    if chunk_ids is not None:
        must.append(models.FieldCondition(key="chunk_id", match=models.MatchAny(any=list(chunk_ids) or ["__none__"])))
    flt = models.Filter(must=must) if must else None
    described = {k: v for k, v in {"applicable_models_any": model_filter, "index": index,
                                   "scope_chunks": len(chunk_ids) if chunk_ids is not None else None}.items() if v}
    request = {"collection": collection_name(index_version), "top_k": top_k, "exact": exact,
               "filter": described or None,
               "vector_dim": int(query_vector.shape[0]),
               "vector_norm": round(float(np.linalg.norm(query_vector)), 4)}
    with client_for(index_version) as c:
        name = collection_name(index_version)
        try:
            res = c.query_points(name, query=query_vector.tolist(), limit=top_k, query_filter=flt,
                                 search_params=models.SearchParams(exact=exact), with_payload=True)
        except (UnexpectedResponse, ValueError) as exc:
            missing = (isinstance(exc, UnexpectedResponse) and exc.status_code == 404
                       or str(exc) == f"Collection {name} not found")
            if missing:
                raise MissingCollection(name) from exc
            raise
    hits = [{"chunk_id": p.payload["chunk_id"], "score": float(p.score), "vector_row": int(p.id)} for p in res.points]
    return hits, request


def drop(index_version: str) -> None:
    from app.replays.cache import protected
    from app.errors import Conflict
    if protected(index_version):
        raise Conflict("제출 또는 실행 중인 벡터 캐시는 제거할 수 없습니다.")
    with client_for(index_version) as c:
        for name in (_restored_collection_name(index_version), collection_name(index_version)):
            if c.collection_exists(name):
                c.delete_collection(name)
