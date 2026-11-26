"""Offline Pipeline: PDF → 파싱 → 청킹 계층 → 인덱스 표현 → 임베딩 → Qdrant.

단계 순서는 고정이고, 각 단계의 기법은 설정의 연산자(app/operators)로 고른다.
- index_version = hash(파싱·청킹 계층·인덱스 표현·임베딩 설정 + 원본 PDF 해시). 같은 설정이면 같은 ID → 재사용.
- 재빌드한 인덱스는 별도 버전에 저장한다. 이전 버전은 그대로 읽을 수 있다.
- 모든 단계가 Trace(stage_type="offline") 로 기록된다.

산출물: parsed/<doc>__<index_version>.jsonl,
        indexes/<iv>/{chunks.jsonl, repr.jsonl, vector_manifest.jsonl, vectors.npy, docs.jsonl, manifest.json}
"""
from __future__ import annotations

from app.pipeline.document_stream import document_stream
from app.pipeline.page_boundaries import preserve_page_boundaries, stream_document

import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

import numpy as np

from app import operators
from app.cancellation import checkpoint
from app.config import (
    IndexSpec,
    PipelineConfig,
    Step,
    get_settings,
    git_commit_sha,
    index_version_id,
    stable_hash,
)
from app.core.chunking.chunkers import chunk_stats
from app.core.chunking.stream import DocStream
from app.core.parsing.pdf_assets import parsed_pdf_rows
from app.core.parsing.pymupdf_parser import file_sha256
from sqlalchemy.exc import NoResultFound
from app.observability.tracer import EXAMPLE_CHARS, EXAMPLE_COUNT, StageHandle, Tracer, new_id
from app.operators._scope import provider_scope
from app.operators.embed_ops import embed_key
from app.pipeline.chunk_levels import build_levels, level_stats
from app.pipeline.index_store import ensure_vector_index
from app.schemas.models import Chunk, Document, DocumentPage, IndexVersion
from app.storage import cache, db, index_records, vector_store
from app.storage.artifacts import write_array, write_json, write_jsonl
from app.storage.index_records import get_index_row, latest_index_version

Progress = Callable[[str], None]


def list_pdfs() -> list[Path]:
    return sorted(get_settings().pdf_dir.glob("*.pdf"))


def find_pdf(filename: str) -> Path | None:
    return next((path for path in list_pdfs() if path.name == filename), None)


def require_pdf(filename: str) -> Path:
    path = find_pdf(filename)
    if path is None:
        raise NoResultFound("PDF를 찾을 수 없습니다.")
    return path


def dataset_version(pdfs: list[Path]) -> str:
    files = []
    for path in sorted(pdfs):
        stat = path.stat()
        files.append((path, stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns))
    return _dataset_version_of(tuple(files))


def current_dataset_version() -> str:
    """지금 data/pdfs 의 dataset_version. 파일이 바뀌지 않았으면 해시를 다시 계산하지 않는다."""
    return dataset_version(list_pdfs())


@lru_cache(maxsize=32)
def _dataset_version_of(files: tuple[tuple[Path, int, int, int], ...]) -> str:
    return "ds_" + stable_hash({path.name: file_sha256(path) for path, *_ in files}, 10)


class BuildContext:
    """빌드 중 연산자에게 주는 것: 캐시된 호출 (LLM 요약 등), API 키.
    scope 는 실행기가 연산자 호출 전에 채우는 공급자 범위 (provider_scoped 연산자면 실행 키·주소)."""

    def __init__(self, cfg: PipelineConfig, openai_api_key: str | None = None):
        self.cfg = cfg
        self.openai_api_key = openai_api_key
        self.scope: tuple[Any, ...] = ()
        self.cache_hits = 0
        self.cache_misses = 0

    def cached(self, stage: str, key_parts: tuple, compute: Callable[[], Any]) -> Any:
        found = cache.cached(stage, self.cfg.cache.mode_for(stage), (*key_parts, *self.scope), compute)
        if found.hit:
            self.cache_hits += 1
        elif found.hit is False:
            self.cache_misses += 1
        return found.value


def vector_manifest_row(chunk: Chunk, text: str, row: int, index: str) -> dict:
    """벡터 한 행이 어디서 왔는지: 인덱스·청크(계층·부모)·문서 위치·적용 모델·실제로 임베딩한 텍스트."""
    return {"vector_row": row, "index": index, **chunk.provenance(), "search_text": text}


@dataclass
class PreparedChunks:
    """단계별 작업에서 이미 청킹한 결과로 인덱스를 만들 때 (파싱·청킹을 다시 하지 않는다)."""
    attempt_id: str
    source_version: str
    units: list[Chunk]
    documents: list[dict[str, Any]]
    # 데이터 탭에서 만든 벡터를 사용할 때는 청크 ID별로 받아 모델을 다시 호출하지 않는다.
    vectors: dict[str, np.ndarray] | None = None
    model: str | None = None
    parsed: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# 단계: 파싱 · 청킹
# ---------------------------------------------------------------------------
def parse_pdf_cached(pdf: Path, cfg: PipelineConfig, st: StageHandle) -> tuple[Document, list[DocumentPage]]:
    """(PDF SHA256, 파싱 연산자·파라미터) 가 같으면 파싱 결과를 재사용한다."""
    op = operators.get("parse", cfg.parse.op)
    # 직접 입력은 JSON의 source_file로 내용을 고른다. 파일 내용이 같아도 이름별 교정 내용은 다를 수 있다.
    file_scope = (pdf.name,) if cfg.parse.op == "manual" else ()
    found = cache.cached(
        "pdf_parsing", cfg.cache.mode_for("pdf_parsing"), (file_sha256(pdf), cfg.parse.model_dump(), *file_scope),
        lambda: op.fn(pdf, op.parse(cfg.parse.params), None),
        encode=lambda v: {"document": v[0].model_dump(mode="json"), "pages": [p.model_dump(mode="json") for p in v[1]]},
        decode=lambda v: (Document.model_validate(v["document"]), [DocumentPage.model_validate(p) for p in v["pages"]]))
    st.mark_cache(found.hit, found.key, found.saved_ms, found.saved_cost)
    checkpoint()
    document, pages = found.value
    if document.source_file != pdf.name:
        source = {"source_file": pdf.name, "document_id": pdf.stem}
        document = document.model_copy(update=source)
        pages = [page.model_copy(update=source) for page in pages]
    return document, pages


@dataclass
class ParsedPdf:
    document: Document
    pages: list[DocumentPage]
    artifact: str            # 쪽마다 본문·링크·그림을 담은 파싱 산출물 키
    summary: dict[str, Any]  # Trace 요약 (쪽 수, 실패한 쪽, 문서 모델, 파싱 시간)


def parse_document(pdf: Path, cfg: PipelineConfig, tracer: Tracer, tag: str, work_id: str | None) -> ParsedPdf:
    """PDF 하나를 파싱하고 산출물을 저장한다 (Trace 단계: pdf_parsing). 인덱스 빌드와 단계별 작업이 함께 쓴다."""
    with tracer.stage("pdf_parsing", input={"file": pdf.name}, config=cfg.parse, after=[]) as st:
        document, pages = parse_pdf_cached(pdf, cfg, st)
        artifact = write_parsed(pdf, document, pages, cfg.parse, tag, work_id)
        st.artifacts.append(artifact)
        st.summary = {**parse_summary(document, pages), "cache_hit": st.cache_hit}
        st.output = {"document": document.model_dump(), "artifact": artifact}
    return ParsedPdf(document, pages, artifact, st.summary)


def write_parsed(pdf: Path, document: Document, pages: list[DocumentPage], parse: Step, tag: str,
                 work_id: str | None) -> str:
    """쪽마다 본문·링크·그림을 담은 파싱 산출물을 저장하고 그 키를 돌려준다."""
    out = f"parsed/{document.document_id}__{tag}.jsonl"
    write_jsonl(out, parsed_pdf_rows(pdf, pages, extract_links=parse.params.get("extract_links", True),
                                     extract_images=parse.params.get("extract_images", True)), work_id=work_id)
    return out


def parse_summary(document: Document, pages: list[DocumentPage]) -> dict:
    return {"pages": len(pages), "failed_pages": [p.pdf_page for p in pages if p.errors],
            "document_models": document.document_models,
            "parse_ms_total": round(sum(p.parse_ms for p in pages), 1)}


def chunk_document(document: Document, pages: list[DocumentPage], cfg: PipelineConfig) -> tuple[DocStream, list[Chunk]]:
    stream = document_stream(document, pages, cfg.chunking)
    return stream, build_levels(stream, cfg.chunking)


def chunking_trace(units: list[Chunk], level_names: list[str]) -> tuple[dict, dict]:
    """청킹 단계 Trace 의 (summary, output)."""
    stats = level_stats(units)
    summary = stats[level_names[0]] if len(level_names) == 1 else {"levels": stats}
    output = {"levels": {name: {"stats": stats.get(name, {}),
                                "first_chunks": [u.model_dump() for u in units if u.level == name][:EXAMPLE_COUNT]}
                         for name in level_names}}
    return summary, output


# ---------------------------------------------------------------------------
# 단계: 인덱스 표현 · 임베딩
# ---------------------------------------------------------------------------
def embed_passages_cached(texts: list[str], step: Step, ctx: BuildContext, st: StageHandle
                          ) -> tuple[np.ndarray, str, dict]:
    """(텍스트, 임베딩 연산자·파라미터) 마다 벡터를 재사용하고, 캐시에 없는 텍스트만 임베딩한다.
    텍스트마다 따로 캐시하므로 cache.cached() 대신 get_many/put_many 를 쓴다.
    반환: (벡터 행렬, 임베딩 모델 이름, 캐시 통계)."""
    mode = ctx.cfg.cache.mode_for("embedding")
    op = operators.get("embed", step.op)
    p = op.parse(step.params)
    ek = embed_key(step.op, step.params)
    scope = provider_scope(op, p, ctx.openai_api_key)
    keys = [cache.make_key("embedding", "passage", t, ek, *scope) for t in texts]
    found = cache.get_many("embedding", keys) if cache.readable(mode) else {}
    missing = [i for i, k in enumerate(keys) if k not in found]
    name = str(step.params.get("model") or step.op)
    fresh: dict[int, np.ndarray] = {}
    if missing:
        embedder = op.fn(p, ctx)  # 모두 캐시에 있으면 모델을 불러오지도 않는다
        name = embedder.name
        t0 = time.perf_counter()
        computed = embedder.embed_passages([texts[i] for i in missing])
        checkpoint()
        each_ms = (time.perf_counter() - t0) * 1000 / len(missing)
        fresh = {i: computed[n] for n, i in enumerate(missing)}
        if cache.writable(mode):
            cache.put_many("embedding", {keys[i]: fresh[i] for i in missing}, compute_ms_each=each_ms)
    rows = [fresh[i] if i in fresh else found[keys[i]].value for i in range(len(texts))]
    dtype = rows[0].dtype if rows else np.float32
    vecs = np.stack([np.asarray(r, dtype=dtype) for r in rows]) if rows else np.zeros((0, 0), dtype=dtype)
    hits = len(texts) - len(missing)
    saved = sum(found[k].compute_ms or 0 for k in keys if k in found)
    if mode == "bypass":
        st.mark_cache(None, None)
    else:
        st.mark_cache(hits == len(texts) and bool(texts), cache.make_key("embedding", "batch", keys), saved)
    return vecs, name, {"cache_hits": hits, "cache_misses": len(missing), "cache_mode": mode}


@dataclass
class VectorRows:
    """모든 임베딩 인덱스의 벡터를 이어 붙인 행렬과, 행마다의 (청크, 인덱스 이름, 색인 텍스트)."""
    units: list[Chunk] = field(default_factory=list)
    index_names: list[str] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    parts: list[np.ndarray] = field(default_factory=list)

    def add(self, index: str, members: list[Chunk], texts: list[str], vecs: np.ndarray) -> None:
        if self.parts and vecs.shape[1] != self.parts[0].shape[1]:
            raise ValueError(f"인덱스 '{index}' 의 벡터 차원({vecs.shape[1]})이 다른 인덱스({self.parts[0].shape[1]})와"
                             " 다릅니다. 한 인덱스 버전 안의 임베딩은 차원이 같아야 합니다.")
        for unit, text in zip(members, texts):
            if unit.vector_row is None:
                unit.vector_row = len(self.units)  # 청크의 대표 벡터 행 = 처음 들어간 인덱스의 행
            self.units.append(unit)
            self.index_names.append(index)
            self.texts.append(text)
        self.parts.append(vecs)

    def matrix(self) -> np.ndarray:
        return np.concatenate(self.parts) if self.parts else np.zeros((0, 0), np.float32)

    def manifest(self) -> list[dict]:
        return [vector_manifest_row(u, t, r, n)
                for r, (u, n, t) in enumerate(zip(self.units, self.index_names, self.texts))]


def _stage_name(base: str, index: str, many: bool) -> str:
    return f"{index}/{base}" if many else base


def represent_index(ix: IndexSpec, members: list[Chunk], ctx: BuildContext, tracer: Tracer, many: bool) -> list[str]:
    """인덱스 하나의 색인 텍스트를 만든다 (Trace 단계: [<인덱스>/]index_text)."""
    with tracer.stage(_stage_name("index_text", ix.name, many), input={"index": ix.name, "level": ix.level,
                                                                       "n": len(members)},
                      config=ix.represent, after=["chunking"]) as st:
        op = operators.get("represent", ix.represent.op)
        p = op.parse(ix.represent.params)
        hits0, misses0 = ctx.cache_hits, ctx.cache_misses
        ctx.scope = provider_scope(op, p, ctx.openai_api_key)
        try:
            texts = op.fn(members, p, ctx)
        finally:
            ctx.scope = ()
        if len(texts) != len(members):
            raise RuntimeError(f"표현 연산자 {ix.represent.op} 가 청크 수와 다른 개수를 돌려주었습니다")
        if ctx.cache_hits > hits0 or ctx.cache_misses > misses0:  # 연산자가 ctx.cached 를 썼을 때만
            st.mark_cache(ctx.cache_misses == misses0, None)
        st.summary = {"index": ix.name, "op": ix.represent.op, "n": len(texts),
                      "chars_avg": round(sum(map(len, texts)) / len(texts), 1) if texts else 0,
                      "cache_hits": ctx.cache_hits - hits0}
        st.output = {"examples": [{"chunk_id": u.chunk_id, "text": t[:EXAMPLE_CHARS]}
                                  for u, t in zip(members[:EXAMPLE_COUNT], texts)]}
    return texts


def embed_index(ix: IndexSpec, texts: list[str], ctx: BuildContext, tracer: Tracer, many: bool
                ) -> tuple[np.ndarray, dict]:
    """인덱스 하나를 임베딩한다 (Trace 단계: [<인덱스>/]embedding). 반환: (벡터, 요약)."""
    with tracer.stage(_stage_name("embedding", ix.name, many), input={"index": ix.name, "n_chunks": len(texts)},
                      config=ix.embedder, after=[_stage_name("index_text", ix.name, many)]) as st:
        t0 = time.perf_counter()
        vecs, model_name, cache_stats = embed_passages_cached(texts, ix.embedder, ctx, st)
        norms = np.linalg.norm(vecs, axis=1)
        st.summary = {"index": ix.name, "model": model_name, "dim": int(vecs.shape[1]), "n": int(vecs.shape[0]),
                      "norm_mean": round(float(norms.mean()), 4),
                      "chunks_per_sec": round(len(texts) / max(time.perf_counter() - t0, 1e-6), 1), **cache_stats}
    return vecs, st.summary


# ---------------------------------------------------------------------------
# 빌드
# ---------------------------------------------------------------------------
def build_index(cfg: PipelineConfig, created_by: str = "unknown", pdfs: list[Path] | None = None,
                progress: Progress = lambda m: None, *, openai_api_key: str | None = None,
                prepared: PreparedChunks | None = None, work_id: str | None = None) -> IndexVersion:
    pdfs = pdfs or list_pdfs()
    if not pdfs:
        raise FileNotFoundError(f"PDF 가 없습니다: {get_settings().pdf_dir}")
    ds = dataset_version(pdfs)
    build_key = index_version_id(cfg, ds)
    if prepared is not None:
        if prepared.source_version != ds:
            raise ValueError("PDF가 바뀌었습니다. 새 작업에서 다시 시작하세요.")
        build_key = f"idx_{stable_hash((build_key, prepared.attempt_id, work_id), 16)}"
    with db.operation_lock("index_build_heads", build_key) as acquired:
        if not acquired:
            raise RuntimeError(f"인덱스 {build_key} 가 이미 빌드 중입니다")
        latest = latest_index_version(build_key)
        existing = get_index_row(latest)
        index_mode = cfg.cache.mode_for("index")
        ready = existing is not None and existing["status"] == "ready"
        if ready and cache.readable(index_mode):
            if existing["embedding_dim"] and ensure_vector_index(latest):
                progress(f"인덱스 {latest} 의 저장된 벡터를 현재 Qdrant 에 복원했습니다")
            else:
                progress(f"인덱스 {latest} 가 이미 존재합니다 (재사용)")
            return IndexVersion.model_validate(existing)
        iv = new_id("idx") if ready else latest
        with db.operation_lock("index_versions", iv) as locked:
            if not locked:
                raise RuntimeError(f"인덱스 {iv} 가 이미 빌드 중입니다")
            if ready:
                progress(f"캐시 정책(index={index_mode})에 따라 인덱스 {iv} 를 다시 빌드합니다")
            meta = _start_build(cfg, iv, ds, created_by, work_id)
            try:
                manifest = _build(cfg, meta, pdfs, progress, openai_api_key, prepared, work_id, rebuilt=ready)
                _finish_build(meta, manifest, build_key, work_id)
            except Exception as e:
                index_records.mark_failed(iv, f"{type(e).__name__}: {e}")
                raise
    progress(f"완료: {iv}")
    return meta


def _start_build(cfg: PipelineConfig, iv: str, ds: str, created_by: str, work_id: str | None) -> IndexVersion:
    """index_versions 에 building 행을 만든다. 실패·중단된 빌드는 같은 ID 에서 지우고 다시 시작한다."""
    if get_index_row(iv):
        vector_store.drop(iv)
        index_records.delete_index_row(iv)
    meta = IndexVersion(index_version=iv, created_by=created_by, dataset_version=ds, pipeline=cfg.index_part(),
                        trace_id=new_id("tr"), git_commit_sha=git_commit_sha(), status="building")
    index_records.insert_building(meta, work_id)
    return meta


def _build(cfg: PipelineConfig, meta: IndexVersion, pdfs: list[Path], progress: Progress,
           openai_api_key: str | None, prepared: PreparedChunks | None, work_id: str | None, *,
           rebuilt: bool) -> dict:
    """파싱 → 청킹 → 표현 → 임베딩 → Qdrant. 산출물을 저장하고 manifest 를 돌려준다."""
    iv = meta.index_version
    tracer = Tracer(stage_type="offline", trace_id=meta.trace_id, work_id=work_id)
    level_names = [lv.name for lv in cfg.chunking.levels]
    with tracer.stage("build_index", input={"pdfs": [p.name for p in pdfs], "index_version": iv},
                      config=cfg.index_part()) as root:
        units = list(prepared.units) if prepared else []
        docs = preserve_page_boundaries(prepared.documents, prepared.parsed, cfg.chunking) if prepared else []
        if prepared and prepared.parsed:
            for document in prepared.parsed["documents"]:
                rows = [row for row in prepared.parsed["rows"] if row["source_file"] == document["source_file"]]
                path = f"parsed/{Path(document['source_file']).stem}__{iv}.jsonl"
                with tracer.stage("pdf_parsing", input={"pdf": document["source_file"], "saved_result": True},
                                  config=cfg.parse) as st:
                    write_jsonl(path, rows, work_id=work_id)
                    st.artifacts.append(path)
                    st.summary = {"pages": len(rows), "reused_parsing": True}
                    st.output = {"document": document, "artifact": path}
        for pdf in ([] if prepared else pdfs):
            progress(f"파싱: {pdf.name} ({cfg.parse.op})")
            parsed = parse_document(pdf, cfg, tracer, iv, work_id)
            document, pages = parsed.document, parsed.pages
            progress(f"청킹: {pdf.name} ({' → '.join(level_names)})")
            with tracer.stage("chunking", input={"document_id": document.document_id, "pages": len(pages)},
                              config=cfg.chunking, after=["pdf_parsing"]) as st:
                stream, doc_units = chunk_document(document, pages, cfg)
                st.summary, st.output = chunking_trace(doc_units, level_names)
            docs.append(stream_document(stream))
            units.extend(doc_units)
        units.sort(key=lambda u: level_names.index(u.level))  # 계층 순서대로 (같은 계층 안에서는 문서 순서)

        many = len(cfg.indexes) > 1
        ctx = BuildContext(cfg, openai_api_key)
        rows = VectorRows()
        repr_rows: list[dict] = []
        embed_summary: dict[str, Any] = {}
        for ix in cfg.indexes:
            members = [u for u in units if u.level == ix.level]
            progress(f"인덱스 '{ix.name}' 표현: {ix.represent.op} ({len(members)} 청크)")
            texts = represent_index(ix, members, ctx, tracer, many)
            repr_rows += [{"index": ix.name, "chunk_id": u.chunk_id, "text": t} for u, t in zip(members, texts)]
            if ix.embedder is None or not members:
                continue
            progress(f"임베딩: 인덱스 '{ix.name}' {len(members)} 청크 ({ix.embedder.op}:{ix.embedder.params.get('model', '')})")
            if prepared is not None and prepared.vectors is not None:
                with tracer.stage(_stage_name("embedding", ix.name, many),
                                  input={"index": ix.name, "n_chunks": len(texts)},
                                  config=ix.embedder, after=[_stage_name("index_text", ix.name, many)]) as st:
                    vecs = np.stack([prepared.vectors[unit.chunk_id] for unit in members])
                    if vecs.ndim != 2 or not vecs.shape[1] or not np.isfinite(vecs).all():
                        raise ValueError("저장된 임베딩 벡터의 차원 또는 값이 올바르지 않습니다.")
                    st.summary = {"index": ix.name, "model": prepared.model, "dim": int(vecs.shape[1]),
                                  "n": len(members), "reused_vectors": True}
                    embed_summary[ix.name] = st.summary
            else:
                vecs, embed_summary[ix.name] = embed_index(ix, texts, ctx, tracer, many)
            rows.add(ix.name, members, texts, vecs)

        vecs = rows.matrix()
        prefix = f"indexes/{iv}"
        write_jsonl(f"{prefix}/chunks.jsonl", units, work_id=work_id)
        write_jsonl(f"{prefix}/repr.jsonl", repr_rows, work_id=work_id)
        write_jsonl(f"{prefix}/docs.jsonl", docs, work_id=work_id)
        write_jsonl(f"{prefix}/vector_manifest.jsonl", rows.manifest(), work_id=work_id)
        write_array(f"{prefix}/vectors.npy", vecs, work_id=work_id)
        if rows.units:
            progress("Qdrant 인덱싱")
            with tracer.stage("vector_indexing", input={"n": len(rows.units)},
                              config={"collection": vector_store.collection_name(iv),
                                      "mode": "server" if get_settings().qdrant_url else "embedded"},
                              after=[_stage_name("embedding", n, many) for n in embed_summary]) as st:
                vector_store.create_and_upsert(iv, rows.units, vecs, rows.index_names)
                st.artifacts.append(f"{prefix}/vectors.npy")
                st.summary = {"collection": vector_store.collection_name(iv), "points": len(rows.units),
                              "indexes": {n: rows.index_names.count(n) for n in dict.fromkeys(rows.index_names)}}

        meta.chunk_count = len(units)
        meta.embedding_dim = int(vecs.shape[1]) if vecs.size else 0
        leaf = [u for u in units if u.level == level_names[-1]]
        root.summary = {"index_version": iv, "chunks": len(units),
                        "levels": {n: sum(1 for u in units if u.level == n) for n in level_names},
                        "vectors": len(rows.units), "index_cache": cfg.cache.mode_for("index"), "rebuilt": rebuilt}
    return {**meta.model_dump(mode="json"), "status": "ready", "chunk_stats": chunk_stats(leaf),
            "levels": level_stats(units), "indexes": embed_summary,
            "lineage": {"parents": sum(1 for u in units if u.child_ids),
                        "children": sum(1 for u in units if u.parent_id)},
            "documents": sorted({u.source_file for u in units})}


def _finish_build(meta: IndexVersion, manifest: dict, build_key: str, work_id: str | None) -> None:
    with db.transaction():
        checkpoint()
        write_json(f"indexes/{meta.index_version}/manifest.json", manifest, work_id=work_id)
        index_records.mark_ready(meta.index_version, meta.chunk_count, meta.embedding_dim, build_key)
    meta.status = "ready"
