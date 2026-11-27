"""인덱스 로딩 (청크 계층·계보, 인덱스별 색인 텍스트, 벡터 행, BM25 통계) — 프로세스 내 캐시.

인덱스 버전 하나 안에 청킹 계층 여러 개(예: parent·child)와 인덱스 여러 개(예: 자식 본문, 부모 요약)가 들어 있다.
  chunks.jsonl          모든 계층의 청크 (level, parent_id, child_ids 로 계보 연결)
  repr.jsonl            인덱스별 색인 텍스트 {index, chunk_id, text}
  vector_manifest.jsonl 벡터 행마다 {vector_row, index, chunk_id, 원문 위치, 색인 텍스트}
  vectors.npy           모든 임베딩 인덱스의 벡터를 이어 붙인 행렬 (행 번호 = Qdrant point id)
  docs.jsonl            문서별 선형 텍스트 (섹션·이웃 확장에서 원문 구간을 자를 때)
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from itertools import pairwise
from typing import Any

import numpy as np
from sqlalchemy.exc import NoResultFound

from app.config import Step, ancestor_levels
from app.core.embedding.embedders import cosine_similarity_matrix
from app.core.retrieval.bm25 import BM25Index
from app.core.retrieval.tokenizer import tokenize_many
from app.observability.tracer import VECTOR_HEAD
from app.pipeline.page_boundaries import PageBoundary, load_page_boundaries
from app.schemas.models import Chunk
from app.storage import db, vector_store
from app.storage.artifacts import read_array, read_jsonl
from app.storage.index_records import get_index_row, index_is_visible


@dataclass
class IndexInfo:
    name: str
    level: str
    embedder: Step | None
    represent: Step
    chunk_ids: list[str]
    texts: list[str]
    rows: list[int | None]            # chunk_ids 와 같은 순서의 벡터 행 (임베딩 없으면 None)

    @cached_property
    def position(self) -> dict[str, int]:
        return {cid: i for i, cid in enumerate(self.chunk_ids)}


@dataclass
class LoadedIndex:
    index_version: str
    units: list[Chunk]
    by_id: dict[str, Chunk]
    pipeline: dict[str, Any]          # {"parse": Step, "chunking": ..., "indexes": [...]}
    levels: dict[str, str | None]     # 계층 → 부모 계층
    indexes: dict[str, IndexInfo]
    known_models: list[str]
    docs: dict[str, str] = field(default_factory=dict)
    page_boundaries: dict[str, tuple[PageBoundary, ...]] = field(default_factory=dict)
    source_documents: dict[str, str] = field(default_factory=dict)

    def vectors(self) -> np.ndarray:
        return read_array(f"indexes/{self.index_version}/vectors.npy")

    # --- 계층 -----------------------------------------------------------
    @cached_property
    def _by_level(self) -> dict[str, list[Chunk]]:
        out: dict[str, list[Chunk]] = {lv: [] for lv in self.levels}
        for u in self.units:
            out.setdefault(u.level, []).append(u)
        return out

    def level_units(self, level: str) -> list[Chunk]:
        return self._by_level.get(level, [])

    def ancestors(self, level: str) -> list[str]:
        """level 의 부모, 조부모, … (가까운 순)."""
        return ancestor_levels(self.levels, level)

    def leaf_units(self) -> list[Chunk]:
        """가장 아래(마지막) 계층의 청크."""
        return self.level_units(list(self.levels)[-1])

    @cached_property
    def _page_neighbors(self) -> dict[str, list[Chunk]]:
        pages: dict[tuple[str, int], list[Chunk]] = {}
        for unit in self.leaf_units():
            if len(unit.pdf_pages) == 1:
                pages.setdefault((unit.document_id, unit.pdf_pages[0]), []).append(unit)
        neighbors: dict[str, list[Chunk]] = {}
        for units in pages.values():
            for left, right in pairwise(sorted(units, key=lambda u: (u.char_start, u.char_end, u.chunk_id))):
                neighbors.setdefault(left.chunk_id, []).append(right)
                neighbors.setdefault(right.chunk_id, []).append(left)
        return neighbors

    def page_neighbors(self, chunk_id: str) -> list[Chunk]:
        """Immediate source siblings on the same physical page, in document order."""
        return self._page_neighbors.get(chunk_id, [])

    @cached_property
    def _sections_by_title(self) -> dict[tuple[str, str], list[Chunk]]:
        sections: dict[tuple[str, str], list[Chunk]] = {}
        for unit in self.leaf_units():
            title = "".join(unit.section_title.casefold().split())
            if title:
                sections.setdefault((unit.source_file, title), []).append(unit)
        return sections

    def referenced_section(self, source_file: str, title: str) -> list[Chunk]:
        """Resolve a same-document title only when it identifies one contiguous section."""
        key = source_file, "".join(title.casefold().split())
        units = self._sections_by_title.get(key, [])
        paths = {tuple(u.section_path) for u in units}
        pages = sorted({page for u in units for page in u.pdf_pages})
        if len(paths) != 1 or any(b > a + 1 for a, b in pairwise(pages)):
            return []
        return units

    @cached_property
    def _source_intervals(self) -> dict[tuple[str, str, tuple[int, ...]], list[Chunk]]:
        by_source: dict[tuple[str, str, tuple[int, ...]], list[Chunk]] = {}
        for unit in self.units:
            by_source.setdefault((unit.level, unit.document_id, tuple(unit.pdf_pages)), []).append(unit)
        return by_source

    def covering_unit(self, unit: Chunk, level: str) -> Chunk | None:
        """Smallest same-page source interval at a separately chunked evidence level."""
        if len(unit.pdf_pages) != 1:
            return None
        group = self._source_intervals.get((level, unit.document_id, tuple(unit.pdf_pages)), ())
        candidates = (other for other in group
                      if other.char_start <= unit.char_start and unit.char_end <= other.char_end)
        return min(candidates, key=lambda v: (v.char_end - v.char_start, v.char_start, v.chunk_id), default=None)

    def ancestor(self, unit: Chunk, level: str) -> Chunk | None:
        cur = unit
        while cur is not None and cur.level != level:
            cur = self.by_id.get(cur.parent_id) if cur.parent_id else None
        return cur

    def descendants(self, unit: Chunk, level: str) -> list[Chunk]:
        frontier = [unit]
        while frontier and frontier[0].level != level:
            frontier = [self.by_id[c] for u in frontier for c in u.child_ids if c in self.by_id]
        return frontier

    def scope_ids(self, hit_ids: list[str], level: str) -> set[str]:
        """앞 단계 결과(어느 계층이든) → 이 계층에서 찾아도 되는 청크 ID (같은 청크, 자식들, 또는 부모)."""
        out: set[str] = set()
        for cid in hit_ids:
            u = self.by_id.get(cid)
            if u is None:
                continue
            if u.level == level:
                out.add(u.chunk_id)
            elif level in self.ancestors(u.level):
                a = self.ancestor(u, level)
                if a:
                    out.add(a.chunk_id)
            else:
                out.update(d.chunk_id for d in self.descendants(u, level))
        return out

    # --- 인덱스 ---------------------------------------------------------
    def index_text(self, name: str | None, chunk_id: str) -> str | None:
        info = self.indexes.get(name or "")
        if info is None:
            info = next((i for i in self.indexes.values() if chunk_id in i.position), None)
        if info is None or chunk_id not in info.position:
            return None
        return info.texts[info.position[chunk_id]]

    def primary_index(self) -> str:
        return next(iter(self.indexes))

    def bm25(self, index: str, tokenizer: str = "kiwi", k1: float = 1.5, b: float = 0.75,
             idf: str = "lucene", *, tokenize_many_fn: Callable[[list[str], str], list[list[str]]] | None = None
             ) -> BM25Index:
        """BM25 statistics; an operator may supply a versioned batch tokenizer."""
        return load_bm25(self.index_version, tokenizer, k1, b, idf, index=index, tokenize_many_fn=tokenize_many_fn)

    # --- 원문 구간 ------------------------------------------------------
    def span_text(self, doc_id: str, start: int, end: int) -> str:
        """문서 원문 [start, end)."""
        return self.docs[doc_id][start:end].strip()


def vector_provenance(index_version: str, rows: list[int]) -> list[dict]:
    """벡터 행 → 청크·원문 위치·임베딩 입력 텍스트. 행 번호는 0부터(vectors.npy 행 = Qdrant point id)."""
    idx = load_index(index_version)
    return _vector_provenance(idx, idx.vectors(), rows)


def vector_preview(index_version: str, offset: int, limit: int) -> dict:
    idx = load_index(index_version)
    vectors = idx.vectors()
    visible = vectors[offset:offset + limit]
    rows = _vector_provenance(idx, vectors, range(offset, offset + len(visible)))
    return {"rows": rows, "total": len(vectors),
            "similarity": cosine_similarity_matrix(visible, visible).tolist() if len(visible) else []}


def _vector_provenance(idx: LoadedIndex, vectors: np.ndarray, rows: Iterable[int]) -> list[dict]:
    by_row = _row_map(idx)
    out = []
    for row in rows:
        if not 0 <= row < len(vectors) or row not in by_row:
            raise IndexError(f"벡터 행 {row} 은 범위(0~{len(vectors) - 1})를 벗어났습니다")
        name, cid = by_row[row]
        chunk = idx.by_id[cid]
        vec = vectors[row]
        emb = idx.indexes[name].embedder
        out.append({
            "index_version": idx.index_version, "vector_row": row, "index": name, "dim": int(vec.shape[0]),
            "norm": round(float(np.linalg.norm(vec)), 6), "head": [round(float(x), 5) for x in vec[:VECTOR_HEAD]],
            "embed": {"provider": emb.op if emb else None, "model": (emb.params.get("model") if emb else None)},
            "chunk": chunk.model_dump(), "search_text": idx.index_text(name, cid),
        })
    return out


def _row_map(idx: LoadedIndex) -> dict[int, tuple[str, str]]:
    return {r: (info.name, cid) for info in idx.indexes.values() for cid, r in zip(info.chunk_ids, info.rows)
            if r is not None}


def rows_for_chunks(index_version: str, chunk_ids: list[str]) -> list[int]:
    idx = load_index(index_version)
    missing = [cid for cid in chunk_ids if cid not in idx.by_id]
    if missing:
        raise NoResultFound(f"인덱스 {index_version} 에 없는 청크: {', '.join(missing[:5])}")
    return [idx.by_id[cid].vector_row for cid in chunk_ids]


def _require_visible_index(index_version: str, owner: str) -> None:
    if not index_is_visible(index_version, owner):
        raise NoResultFound("인덱스를 찾을 수 없습니다.")


def visible_vector_row(index_version: str, owner: str, row: int) -> dict:
    _require_visible_index(index_version, owner)
    return vector_provenance(index_version, [row])[0]


def visible_chunk_provenance(index_version: str, owner: str, chunk_ids: list[str]) -> list[dict]:
    _require_visible_index(index_version, owner)
    return vector_provenance(index_version, rows_for_chunks(index_version, chunk_ids))


@lru_cache(maxsize=8)
def load_index(index_version: str) -> LoadedIndex:
    row = get_index_row(index_version)
    if row is None or row["status"] != "ready":
        raise ValueError(f"인덱스 {index_version} 가 없거나 준비되지 않았습니다")
    prefix = f"indexes/{index_version}"
    units = [Chunk.model_validate(r) for r in read_jsonl(f"{prefix}/chunks.jsonl")]
    pipe = row["pipeline"]
    levels = {lv["name"]: lv.get("within") for lv in pipe["chunking"]["levels"]}
    by_id = {c.chunk_id: c for c in units}
    texts: dict[str, list[tuple[str, str]]] = {}
    for r in read_jsonl(f"{prefix}/repr.jsonl"):
        texts.setdefault(r["index"], []).append((r["chunk_id"], r["text"]))
    rows_of: dict[tuple[str, str], int] = {(m["index"], m["chunk_id"]): m["vector_row"]
                                           for m in read_jsonl(f"{prefix}/vector_manifest.jsonl")}
    infos: dict[str, IndexInfo] = {}
    for spec in pipe["indexes"]:
        pairs = texts.get(spec["name"], [])
        emb = Step.model_validate(spec["embedder"]) if spec.get("embedder") else None
        infos[spec["name"]] = IndexInfo(spec["name"], spec["level"], emb, Step.model_validate(spec["represent"]),
                                        [c for c, _ in pairs], [t for _, t in pairs],
                                        [rows_of.get((spec["name"], c)) for c, _ in pairs])
    documents = read_jsonl(f"{prefix}/docs.jsonl")
    docs = {d["document_id"]: d["text"] for d in documents}
    pages = load_page_boundaries(row, documents, units)
    sources = {d["source_file"]: d["document_id"] for d in documents}
    known = sorted({m for c in units for m in c.applicable_models})
    return LoadedIndex(index_version, units, by_id, pipe, levels, infos, known, docs, pages, sources)


def ensure_vector_index(index_version: str) -> bool:
    def load_artifacts() -> tuple[list[Chunk], np.ndarray, list[str]]:
        idx = load_index(index_version)
        if not idx.units:
            raise ValueError(f"인덱스 {index_version}의 청크 파일이 없거나 비어 있습니다")
        vectors = idx.vectors()
        by_row = _row_map(idx)
        order = sorted(by_row)
        return [idx.by_id[by_row[r][1]] for r in order], vectors[order], [by_row[r][0] for r in order]

    with db.operation_lock("vector_collections", index_version, timeout=60) as acquired:
        if not acquired:
            raise RuntimeError(f"인덱스 {index_version}의 벡터 저장소 복원 대기 시간이 초과되었습니다")
        return vector_store.restore_if_missing(index_version, load_artifacts)


@lru_cache(maxsize=16)
def _tokens(index_version: str, tokenizer: str, index: str,
            tokenize_many_fn: Callable[[list[str], str], list[list[str]]] | None = None) -> tuple[tuple[str, ...], ...]:
    idx = load_index(index_version)
    fn = tokenize_many_fn or tokenize_many
    return tuple(tuple(t) for t in fn(idx.indexes[index].texts, tokenizer))


@lru_cache(maxsize=16)
def load_bm25(index_version: str, tokenizer: str = "kiwi", k1: float = 1.5, b: float = 0.75,
              idf: str = "lucene", index: str | None = None, *,
              tokenize_many_fn: Callable[[list[str], str], list[list[str]]] | None = None) -> BM25Index:
    """BM25 통계. 인자 이름은 BM25 연산자 파라미터(tokenizer, k1, b, idf)와 같다."""
    idx = load_index(index_version)
    name = index or idx.primary_index()
    toks = _tokens(index_version, tokenizer, name, tokenize_many_fn)
    return BM25Index(list(idx.indexes[name].chunk_ids), [list(t) for t in toks], k1=k1, b=b, idf_variant=idf)


def clear_caches() -> None:
    """프로세스 안의 인덱스·BM25 캐시를 비운다 (DB 경로가 바뀌었을 때 — 테스트용)."""
    for cached in (load_index, load_bm25, _tokens):
        cached.cache_clear()
