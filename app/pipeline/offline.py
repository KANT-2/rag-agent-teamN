"""Offline Pipeline: PDF → 파싱 → 청킹 계층 → 인덱스 표현 → 임베딩 → Qdrant.

단계 순서는 고정이고, 각 단계의 기법은 설정의 연산자(app/operators)로 고른다.
- index_version = hash(파싱·청킹 계층·인덱스 표현·임베딩 설정 + 원본 PDF 해시). 같은 설정이면 같은 ID → 재사용.
  v1 로 똑같이 표현되는 설정은 예전 index_version 그대로 (기존 인덱스 재사용).
- 재빌드한 인덱스는 별도 버전에 저장한다. 이전 버전은 그대로 읽을 수 있다.
- 모든 단계가 Trace(stage_type="offline") 로 기록된다.

산출물: artifacts/parsed/<doc>__<parse_hash>.jsonl,
        artifacts/indexes/<iv>/{chunks.jsonl, repr.jsonl, vector_manifest.jsonl, vectors.npy, docs.jsonl, manifest.json}
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from app import operators
from app.cancellation import checkpoint
from app.config import PipelineConfig, Step, git_commit_sha, get_settings, index_version_id, stable_hash
from app.core.chunking.chunkers import chunk_stats
from app.core.chunking.levels import build_levels, level_stats
from app.core.chunking.stream import build_stream
from app.core.generation.providers import openai_cache_scope
from app.core.parsing.pdf_assets import parsed_pdf_rows
from app.core.parsing.pymupdf_parser import file_sha256
from app.observability.tracer import Tracer, new_id
from app.operators.embed_ops import embed_key
from app.operators.parse_ops import parse_config
from app.pipeline.index_store import ensure_vector_index
from app.schemas.models import Chunk, Document, DocumentPage, IndexVersion
from app.storage import cache, db, vector_store
from app.storage.artifacts import write_array, write_json, write_jsonl


def list_pdfs() -> list[Path]:
    return sorted(get_settings().pdf_dir.glob("*.pdf"))


def dataset_version(pdfs: list[Path]) -> str:
    return "ds_" + stable_hash({p.name: file_sha256(p) for p in pdfs}, 10)


def get_index_row(iv: str) -> dict | None:
    rows = db.query("SELECT * FROM index_versions WHERE index_version=?", (iv,),
                    json_cols=("parse_config", "chunk_config", "embed_config"))
    return rows[0] if rows else None


def latest_index_version(build_key: str) -> str:
    row = db.get_conn().execute("SELECT index_version FROM index_build_heads WHERE build_key=?", (build_key,)).fetchone()
    return row["index_version"] if row else build_key


class BuildContext:
    """빌드 중 연산자에게 주는 것: 캐시된 호출 (LLM 요약 등), API 키."""

    def __init__(self, cfg: PipelineConfig, openai_api_key: str | None = None):
        self.cfg = cfg
        self.openai_api_key = openai_api_key
        self.cache_hits = 0
        self.cache_misses = 0

    def cached(self, stage: str, key_parts: tuple, compute: Callable[[], Any]) -> Any:
        mode = self.cfg.cache.mode_for(stage)
        if mode == "bypass":
            return compute()
        key = cache.make_key(stage, *key_parts)
        if cache.readable(mode):
            entry = cache.get(stage, key)
            if entry is not None:
                self.cache_hits += 1
                return entry.value
        t0 = time.perf_counter()
        value = compute()
        self.cache_misses += 1
        if cache.writable(mode):
            cache.put(stage, key, value, compute_ms=(time.perf_counter() - t0) * 1000)
        return value


def parse_key(step: Step) -> dict:
    """파싱 캐시 키·산출물 이름 재료. 기본 파서는 예전 ParseConfig 값 그대로 (예전 캐시 재사용)."""
    pc = parse_config(step.op, step.params)
    return pc.model_dump() if pc is not None else step.model_dump()


def vector_manifest_row(chunk: Chunk, text: str, row: int, index: str) -> dict:
    """벡터 한 행이 어디서 왔는지: 인덱스·청크(계층·부모)·문서 위치·적용 모델·실제로 임베딩한 텍스트."""
    return {
        "vector_row": row, "index": index, "chunk_id": chunk.chunk_id, "level": chunk.level,
        "parent_id": chunk.parent_id, "document_id": chunk.document_id,
        "source_file": chunk.source_file, "pdf_pages": chunk.pdf_pages, "printed_pages": chunk.printed_pages,
        "section_path": chunk.section_path, "char_start": chunk.char_start, "char_end": chunk.char_end,
        "applicable_models": chunk.applicable_models, "model_scope_basis": chunk.model_scope_basis,
        "search_text": text,
    }


@dataclass
class PreparedChunks:
    attempt_id: str
    source_version: str
    units: list[Chunk]
    document: dict[str, Any]


def build_index(cfg: PipelineConfig, created_by: str = "unknown", pdfs: list[Path] | None = None,
                progress: Callable[[str], None] = lambda m: None, *, openai_api_key: str | None = None,
                prepared: PreparedChunks | None = None, work_id: str | None = None) -> IndexVersion:
    pdfs = pdfs or list_pdfs()
    if not pdfs:
        raise FileNotFoundError(f"PDF 가 없습니다: {get_settings().pdf_dir}")
    ds = dataset_version(pdfs)
    iv = index_version_id(cfg, ds)
    if prepared is not None:
        if len(pdfs) != 1 or prepared.source_version != ds:
            raise ValueError("PDF가 바뀌었습니다. 새 작업에서 다시 시작하세요.")
        iv = f"idx_{stable_hash((iv, prepared.attempt_id, work_id), 16)}"
    build_key = iv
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
            return _build_index(cfg, created_by, pdfs, progress, ds, iv, openai_api_key, prepared, work_id,
                                build_key, index_mode, ready)


def parse_cached(pdf: Path, cfg: PipelineConfig, st) -> tuple[Document, list[DocumentPage]]:
    """(PDF SHA256, 파싱 연산자·파라미터) 가 같으면 파싱 결과를 재사용한다."""
    op = operators.get("parse", cfg.parse.op)
    run = lambda: op.fn(pdf, op.parse(cfg.parse.params), None)  # noqa: E731
    mode = cfg.cache.mode_for("pdf_parsing")
    if mode == "bypass":
        st.mark_cache(None, None)
        return run()
    key = cache.make_key("pdf_parsing", file_sha256(pdf), parse_key(cfg.parse))
    if cache.readable(mode):
        entry = cache.get("pdf_parsing", key)
        if entry is not None:
            st.mark_cache(True, key, entry.compute_ms)
            return (Document.model_validate(entry.value["document"]),
                    [DocumentPage.model_validate(p) for p in entry.value["pages"]])
    t0 = time.perf_counter()
    document, pages = run()
    checkpoint()
    if cache.writable(mode):
        cache.put("pdf_parsing", key, {"document": document.model_dump(mode="json"),
                                       "pages": [p.model_dump(mode="json") for p in pages]},
                  compute_ms=(time.perf_counter() - t0) * 1000)
    st.mark_cache(False, key)
    return document, pages


def _embed_cached(texts: list[str], step: Step, ctx: BuildContext, st) -> tuple[np.ndarray, str, dict]:
    """(텍스트, 임베딩 연산자·파라미터) 마다 벡터를 재사용하고, 캐시에 없는 텍스트만 임베딩한다.
    반환: (벡터 행렬, 임베딩 모델 이름, 캐시 통계)."""
    mode = ctx.cfg.cache.mode_for("embedding")
    ek = embed_key(step.op, step.params)
    if step.op == "openai":
        ek = {**ek, "provider_scope": openai_cache_scope(ctx.openai_api_key)}
    keys = [cache.make_key("embedding", "passage", t, ek) for t in texts]
    found = cache.get_many("embedding", keys) if cache.readable(mode) else {}
    missing = [i for i, k in enumerate(keys) if k not in found]
    name = str(step.params.get("model") or step.op)
    fresh: dict[int, np.ndarray] = {}
    if missing:
        op = operators.get("embed", step.op)
        embedder = op.fn(op.parse(step.params), ctx)  # 모두 캐시에 있으면 모델을 불러오지도 않는다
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


def index_columns(cfg: PipelineConfig) -> tuple[dict, dict, dict]:
    """index_versions 의 (parse_config, chunk_config, embed_config). v1 과 같으면 예전 모양 그대로."""
    legacy = cfg.legacy_index()
    if legacy is not None:
        return legacy.parse.model_dump(), legacy.chunk.model_dump(), legacy.embed.model_dump()
    first = next((ix.embedder for ix in cfg.indexes if ix.embedder), None)
    return (cfg.parse.model_dump(),
            {"version": 2, "chunking": cfg.chunking.model_dump(), "indexes": [ix.model_dump() for ix in cfg.indexes]},
            first.model_dump() if first else {})


def _stage_name(base: str, name: str, many: bool) -> str:
    return f"{name}/{base}" if many else base


def _build_index(cfg: PipelineConfig, created_by: str, pdfs: list[Path],
                 progress: Callable[[str], None], ds: str, iv: str, openai_api_key: str | None,
                 prepared: PreparedChunks | None, work_id: str | None, build_key: str, index_mode: str,
                 rebuild: bool) -> IndexVersion:
    if rebuild:
        progress(f"캐시 정책(index={index_mode})에 따라 인덱스 {iv} 를 다시 빌드합니다")
    if get_index_row(iv):  # 실패·중단된 빌드만 같은 ID에서 복구한다.
        vector_store.drop(iv)
        db.get_conn().execute("DELETE FROM index_versions WHERE index_version=?", (iv,))

    legacy = cfg.legacy_index()
    parse_col, chunk_col, embed_col = index_columns(cfg)
    tracer = Tracer(stage_type="offline", work_id=work_id)
    meta = IndexVersion(index_version=iv, created_by=created_by, dataset_version=ds,
                        parse_config=parse_col, chunk_config=chunk_col,
                        embed_config=embed_col, trace_id=tracer.trace_id, git_commit_sha=git_commit_sha())
    db.get_conn().execute(
        "INSERT INTO index_versions (index_version, created_at, created_by, dataset_version, parse_config,"
        " chunk_config, embed_config, status, trace_id, git_commit_sha, work_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (iv, meta.created_at.isoformat(), created_by, ds, db.dumps(meta.parse_config), db.dumps(meta.chunk_config),
         db.dumps(meta.embed_config), "building", tracer.trace_id, meta.git_commit_sha, work_id),
    )
    try:
        with tracer.stage("build_index", input={"pdfs": [p.name for p in pdfs], "index_version": iv},
                          config=cfg.index_key()) as root:
            all_units = list(prepared.units) if prepared else []
            docs = [prepared.document] if prepared else []
            level_names = [lv.name for lv in cfg.chunking.levels]
            asset_options = {key: cfg.parse.params.get(key, True) for key in ("extract_links", "extract_images")}
            for pdf in ([] if prepared else pdfs):
                progress(f"파싱: {pdf.name} ({cfg.parse.op})")
                with tracer.stage("pdf_parsing", input={"file": pdf.name}, config=cfg.parse, after=[]) as st:
                    document, pages = parse_cached(pdf, cfg, st)
                    out = f"parsed/{document.document_id}__{iv}.jsonl"
                    write_jsonl(out, parsed_pdf_rows(pdf, pages, **asset_options))
                    st.artifacts.append(out)
                    st.summary = {"pages": len(pages), "failed_pages": [p.pdf_page for p in pages if p.errors],
                                  "document_models": document.document_models,
                                  "parse_ms_total": round(sum(p.parse_ms for p in pages), 1)}
                    st.output = {"document": document.model_dump(), "artifact": out}
                progress(f"청킹: {pdf.name} ({' → '.join(level_names)})")
                with tracer.stage("chunking", input={"document_id": document.document_id, "pages": len(pages)},
                                  config=cfg.chunking, after=["pdf_parsing"]) as st:
                    stream = build_stream(document, pages, skip_front_matter=cfg.chunking.skip_front_matter)
                    units = build_levels(stream, cfg.chunking, legacy.chunk if legacy else None)
                    stats = level_stats(units)
                    st.summary = stats[level_names[0]] if len(level_names) == 1 else {"levels": stats}
                    st.output = {"levels": {name: {"stats": stats.get(name, {}),
                                                   "first_chunks": [u.model_dump() for u in units if u.level == name][:3]}
                                            for name in level_names}}
                docs.append({"document_id": document.document_id, "source_file": document.source_file,
                             "text": stream.text})
                all_units.extend(units)
            # 계층 순서대로 (같은 계층 안에서는 문서 순서) — 계층이 하나면 예전과 같은 순서
            all_units.sort(key=lambda u: level_names.index(u.level))
            by_id = {u.chunk_id: u for u in all_units}

            many = len(cfg.indexes) > 1
            repr_rows: list[dict] = []
            row_units: list[Chunk] = []
            row_index: list[str] = []
            row_text: list[str] = []
            vec_parts: list[np.ndarray] = []
            embed_summary: dict[str, Any] = {}
            ctx = BuildContext(cfg, openai_api_key)
            for ix in cfg.indexes:
                members = [u for u in all_units if u.level == ix.level]
                name = _stage_name("index_text", ix.name, many)
                progress(f"인덱스 '{ix.name}' 표현: {ix.represent.op} ({len(members)} 청크)")
                with tracer.stage(name, input={"index": ix.name, "level": ix.level, "n": len(members)},
                                  config=ix.represent, after=["chunking"]) as st:
                    op = operators.get("represent", ix.represent.op)
                    hits0, misses0 = ctx.cache_hits, ctx.cache_misses
                    texts = op.fn(members, op.parse(ix.represent.params), ctx)
                    if len(texts) != len(members):
                        raise RuntimeError(f"표현 연산자 {ix.represent.op} 가 청크 수와 다른 개수를 돌려주었습니다")
                    if op.cache:
                        st.mark_cache(ctx.cache_misses == misses0 and ctx.cache_hits > hits0, None)
                    st.summary = {"index": ix.name, "op": ix.represent.op, "n": len(texts),
                                  "chars_avg": round(sum(map(len, texts)) / len(texts), 1) if texts else 0,
                                  "cache_hits": ctx.cache_hits - hits0}
                    st.output = {"examples": [{"chunk_id": u.chunk_id, "text": t[:600]} for u, t in zip(members[:3], texts)]}
                repr_rows += [{"index": ix.name, "chunk_id": u.chunk_id, "text": t} for u, t in zip(members, texts)]
                if ix.embedder is None or not members:
                    continue
                progress(f"임베딩: 인덱스 '{ix.name}' {len(members)} 청크 ({ix.embedder.op}:{ix.embedder.params.get('model', '')})")
                with tracer.stage(_stage_name("embedding", ix.name, many), input={"index": ix.name, "n_chunks": len(members)},
                                  config=ix.embedder, after=[name]) as st:
                    t0 = time.perf_counter()
                    vecs, model_name, cache_stats = _embed_cached(texts, ix.embedder, ctx, st)
                    if vec_parts and vecs.shape[1] != vec_parts[0].shape[1]:
                        raise ValueError(f"인덱스 '{ix.name}' 의 벡터 차원({vecs.shape[1]})이 다른 인덱스({vec_parts[0].shape[1]})와"
                                         " 다릅니다. 한 인덱스 버전 안의 임베딩은 차원이 같아야 합니다.")
                    norms = np.linalg.norm(vecs, axis=1)
                    st.summary = {"index": ix.name, "model": model_name, "dim": int(vecs.shape[1]), "n": int(vecs.shape[0]),
                                  "norm_mean": round(float(norms.mean()), 4),
                                  "chunks_per_sec": round(len(members) / max(time.perf_counter() - t0, 1e-6), 1),
                                  **cache_stats}
                    embed_summary[ix.name] = st.summary
                for u, t in zip(members, texts):
                    if u.vector_row is None:
                        u.vector_row = len(row_units)  # 청크의 대표 벡터 행 = 처음 들어간 인덱스의 행
                    row_units.append(u)
                    row_index.append(ix.name)
                    row_text.append(t)
                vec_parts.append(vecs)

            vecs = np.concatenate(vec_parts) if vec_parts else np.zeros((0, 0), np.float32)
            prefix = f"indexes/{iv}"
            write_jsonl(f"{prefix}/chunks.jsonl", all_units)
            write_jsonl(f"{prefix}/repr.jsonl", repr_rows)
            write_jsonl(f"{prefix}/docs.jsonl", docs)
            write_jsonl(f"{prefix}/vector_manifest.jsonl",
                        [vector_manifest_row(u, t, r, n) for r, (u, n, t) in enumerate(zip(row_units, row_index, row_text))])
            vec_path = f"{prefix}/vectors.npy"
            write_array(vec_path, vecs)

            if len(row_units):
                progress("Qdrant 인덱싱")
                with tracer.stage("vector_indexing", input={"n": len(row_units)},
                                  config={"collection": vector_store.collection_name(iv),
                                          "mode": "server" if get_settings().qdrant_url else "embedded"},
                                  after=[_stage_name("embedding", n, many) for n in embed_summary]) as st:
                    vector_store.create_and_upsert(iv, row_units, vecs, index_names=None if legacy else row_index)
                    st.artifacts.append(vec_path)
                    st.summary = {"collection": vector_store.collection_name(iv), "points": len(row_units),
                                  "indexes": {n: row_index.count(n) for n in dict.fromkeys(row_index)}}

            leaf = [u for u in all_units if u.level == level_names[-1]]
            meta.chunk_count = len(all_units)
            meta.embedding_dim = int(vecs.shape[1]) if vecs.size else 0
            meta.status = "ready"
            manifest = {**meta.model_dump(mode="json"), "chunk_stats": chunk_stats(leaf),
                        "levels": level_stats(all_units), "indexes": embed_summary,
                        "lineage": {"parents": sum(1 for u in all_units if u.child_ids),
                                    "children": sum(1 for u in all_units if u.parent_id)},
                        "documents": sorted({u.source_file for u in all_units})}
            root.summary = {"index_version": iv, "chunks": len(all_units), "levels": {n: sum(1 for u in all_units if u.level == n)
                                                                                      for n in level_names},
                            "vectors": len(row_units), "index_cache": index_mode, "rebuilt": rebuild}
        with db.transaction() as conn:
            checkpoint()
            write_json(f"indexes/{iv}/manifest.json", manifest)
            conn.execute("UPDATE index_versions SET status='ready', chunk_count=?, embedding_dim=? WHERE index_version=?",
                         (meta.chunk_count, meta.embedding_dim, iv))
            conn.execute("INSERT INTO index_build_heads VALUES (?, ?) "
                         "ON CONFLICT(build_key) DO UPDATE SET index_version=excluded.index_version", (build_key, iv))
    except Exception as e:
        db.get_conn().execute("UPDATE index_versions SET status='failed', error=? WHERE index_version=?",
                              (f"{type(e).__name__}: {e}", iv))
        raise
    progress(f"완료: {iv}")
    _ = by_id
    return meta
