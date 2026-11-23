"""인덱스 로딩 (청크 계층·계보, 인덱스별 색인 텍스트, 벡터 행, BM25 통계) — 프로세스 내 캐시.

인덱스 버전 하나 안에 청킹 계층 여러 개(예: parent·child)와 인덱스 여러 개(예: 자식 본문, 부모 요약)가 들어 있다.
  chunks.jsonl          모든 계층의 청크 (level, parent_id, child_ids 로 계보 연결)
  repr.jsonl            인덱스별 색인 텍스트 {index, chunk_id, text}
  vector_manifest.jsonl 벡터 행마다 {vector_row, index, chunk_id, 원문 위치, 색인 텍스트}
  vectors.npy           모든 임베딩 인덱스의 벡터를 이어 붙인 행렬 (행 번호 = Qdrant point id)
  docs.jsonl            문서별 선형 텍스트 (섹션·이웃 확장에서 원문 구간을 자를 때)
예전(v1) 인덱스는 계층 'chunk' 하나, 인덱스 'chunk' 하나이고 chunks.jsonl 순서 = 벡터 행이다.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from typing import Any

import numpy as np

from app.config import ChunkConfig, Step, v1_to_v2
from app.core.chunking.chunkers import search_text
from app.core.embedding.embedders import cosine_similarity_matrix
from app.core.retrieval.bm25 import BM25Index
from app.core.retrieval.tokenizer import tokenize_many
from app.schemas.models import Chunk
from app.storage import db, vector_store
from app.storage.artifacts import artifact_exists, read_array, read_jsonl

JSON_COLS = ("parse_config", "chunk_config", "embed_config")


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
    pipeline: dict[str, Any]          # {"parse": Step, "chunking": ..., "indexes": [...]} (v2 모양)
    levels: dict[str, str | None]     # 계층 → 부모 계층
    indexes: dict[str, IndexInfo]
    known_models: list[str]
    legacy: bool
    docs: dict[str, str] = field(default_factory=dict)

    # --- 호환 -----------------------------------------------------------
    @property
    def chunks(self) -> list[Chunk]:
        """가장 아래(마지막) 계층의 청크 — 예전 코드·평가용."""
        return self.level_units(list(self.levels)[-1])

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

    def parent_level(self, level: str) -> str | None:
        return self.levels.get(level)

    def ancestors(self, level: str) -> list[str]:
        out, cur = [], self.levels.get(level)
        while cur:
            out.append(cur)
            cur = self.levels.get(cur)
        return out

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
    def index_unit_ids(self, name: str) -> list[str]:
        return self.indexes[name].chunk_ids

    def index_text(self, name: str | None, chunk_id: str) -> str | None:
        info = self.indexes.get(name or "")
        if info is None:
            info = next((i for i in self.indexes.values() if chunk_id in i.position), None)
        if info is None or chunk_id not in info.position:
            return None
        return info.texts[info.position[chunk_id]]

    def primary_index(self) -> str:
        return next(iter(self.indexes))

    # --- 원문 구간 ------------------------------------------------------
    def span_text(self, doc_id: str, start: int, end: int, units: list[Chunk]) -> str:
        """문서 원문 [start, end). 원문이 없는 예전 인덱스는 청크 본문을 겹침 없이 이어 붙인다."""
        doc = self.docs.get(doc_id)
        if doc is not None:
            return doc[start:end].strip()
        parts, covered = [], start
        for u in sorted(units, key=lambda u: u.char_start):
            if u.char_end <= covered:
                continue
            text = u.text
            if u.char_start < covered:  # 겹친 앞부분을 대략 덜어 낸다 (strip 때문에 오차가 있을 수 있음)
                text = text[covered - u.char_start:]
            parts.append(text.strip())
            covered = u.char_end
        return "\n".join(p for p in parts if p)


def _legacy_pipeline(row: dict) -> dict[str, Any]:
    v2 = v1_to_v2({"parse": row["parse_config"], "chunk": row["chunk_config"], "embed": row["embed_config"]})
    return {"parse": v2["parse"], "chunking": v2["chunking"], "indexes": v2["indexes"]}


def index_pipeline(row: dict) -> dict[str, Any]:
    """index_versions 행 → v2 모양 {parse, chunking, indexes} (예전 행은 변환)."""
    cc = row["chunk_config"]
    if isinstance(cc, dict) and "chunking" in cc:
        return {"parse": row["parse_config"], "chunking": cc["chunking"], "indexes": cc["indexes"]}
    return _legacy_pipeline(row)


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
            "norm": round(float(np.linalg.norm(vec)), 6), "head": [round(float(x), 5) for x in vec[:8]],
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
        raise KeyError(f"인덱스 {index_version} 에 없는 청크: {', '.join(missing[:5])}")
    return [idx.by_id[cid].vector_row for cid in chunk_ids]


def list_indexes(status: str | None = "ready") -> list[dict]:
    sql = "SELECT * FROM index_versions WHERE work_id IS NULL" + (" AND status=?" if status else "") + " ORDER BY created_at DESC"
    rows = db.query(sql, (status,) if status else (), json_cols=JSON_COLS)
    for r in rows:
        try:
            r["pipeline"] = index_pipeline(r)
        except Exception:  # noqa: BLE001 - 망가진 예전 행이 목록 전체를 막지 않게
            r["pipeline"] = None
    return rows


def index_is_visible(index_version: str, owner: str | None = None) -> bool:
    return db.get_conn().execute(
        "SELECT 1 FROM index_versions i LEFT JOIN rag_work w ON w.work_id=i.work_id "
        "WHERE i.index_version=? AND (i.work_id IS NULL OR w.owner=?)", (index_version, owner),
    ).fetchone() is not None


@lru_cache(maxsize=8)
def load_index(index_version: str) -> LoadedIndex:
    rows = db.query("SELECT * FROM index_versions WHERE index_version=?", (index_version,), json_cols=JSON_COLS)
    if not rows or rows[0]["status"] != "ready":
        raise ValueError(f"인덱스 {index_version} 가 없거나 준비되지 않았습니다")
    row = rows[0]
    prefix = f"indexes/{index_version}"
    units = [Chunk.model_validate(r) for r in read_jsonl(f"{prefix}/chunks.jsonl")]
    pipe = index_pipeline(row)
    legacy = not (isinstance(row["chunk_config"], dict) and "chunking" in row["chunk_config"])
    levels = {lv["name"]: lv.get("within") for lv in pipe["chunking"]["levels"]}
    by_id = {c.chunk_id: c for c in units}
    infos: dict[str, IndexInfo] = {}
    if legacy:
        chunk_cfg = ChunkConfig(**row["chunk_config"])
        for vector_row, chunk in enumerate(units):
            chunk.vector_row = vector_row  # chunks.jsonl 순서 = vectors.npy 행 (예전 인덱스 규칙)
        spec = pipe["indexes"][0]
        infos["chunk"] = IndexInfo("chunk", "chunk", Step.model_validate(spec["embedder"]),
                                   Step.model_validate(spec["represent"]), [c.chunk_id for c in units],
                                   [search_text(c, chunk_cfg) for c in units], list(range(len(units))))
    else:
        texts: dict[str, list[tuple[str, str]]] = {}
        for r in read_jsonl(f"{prefix}/repr.jsonl"):
            texts.setdefault(r["index"], []).append((r["chunk_id"], r["text"]))
        rows_of: dict[tuple[str, str], int] = {(m["index"], m["chunk_id"]): m["vector_row"]
                                               for m in read_jsonl(f"{prefix}/vector_manifest.jsonl")}
        for spec in pipe["indexes"]:
            pairs = texts.get(spec["name"], [])
            emb = Step.model_validate(spec["embedder"]) if spec.get("embedder") else None
            infos[spec["name"]] = IndexInfo(spec["name"], spec["level"], emb, Step.model_validate(spec["represent"]),
                                            [c for c, _ in pairs], [t for _, t in pairs],
                                            [rows_of.get((spec["name"], c)) for c, _ in pairs])
    docs = {}
    if artifact_exists(f"{prefix}/docs.jsonl"):
        docs = {d["document_id"]: d["text"] for d in read_jsonl(f"{prefix}/docs.jsonl")}
    known = sorted({m for c in units for m in c.applicable_models})
    return LoadedIndex(index_version, units, by_id, pipe, levels, infos, known, legacy, docs)


def ensure_vector_index(index_version: str) -> bool:
    def load_artifacts() -> tuple[list[Chunk], np.ndarray, list[str] | None]:
        idx = load_index(index_version)
        if not idx.units:
            raise ValueError(f"인덱스 {index_version}의 청크 파일이 없거나 비어 있습니다")
        vectors = idx.vectors()
        if idx.legacy:
            return idx.units, vectors, None
        by_row = _row_map(idx)
        order = sorted(by_row)
        return [idx.by_id[by_row[r][1]] for r in order], vectors[order], [by_row[r][0] for r in order]

    with db.operation_lock("vector_collections", index_version, timeout=60) as acquired:
        if not acquired:
            raise RuntimeError(f"인덱스 {index_version}의 벡터 저장소 복원 대기 시간이 초과되었습니다")
        return vector_store.restore_if_missing(index_version, load_artifacts)


@lru_cache(maxsize=16)
def _tokens(index_version: str, mode: str, index: str) -> tuple[tuple[str, ...], ...]:
    idx = load_index(index_version)
    return tuple(tuple(t) for t in tokenize_many(idx.indexes[index].texts, mode))


@lru_cache(maxsize=16)
def load_bm25(index_version: str, mode: str = "kiwi", k1: float = 1.5, b: float = 0.75,
              idf_variant: str = "lucene", index: str | None = None) -> BM25Index:
    idx = load_index(index_version)
    name = index or idx.primary_index()
    toks = _tokens(index_version, mode, name)
    return BM25Index(list(idx.indexes[name].chunk_ids), [list(t) for t in toks], k1=k1, b=b, idf_variant=idf_variant)


__all__ = ["LoadedIndex", "IndexInfo", "load_index", "load_bm25", "list_indexes", "index_pipeline",
           "vector_provenance", "rows_for_chunks", "ensure_vector_index"]
