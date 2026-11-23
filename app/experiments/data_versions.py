"""저장된 파싱·청킹·임베딩 결과로 다음 단계와 검색을 실행한다."""
from __future__ import annotations

import base64
import time
from collections.abc import Callable
from functools import lru_cache
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from app import operators
from app.config import ChunkingSpec, PipelineConfig, Step
from app.core.embedding.embedders import cosine_similarity_matrix
from app.core.parsing.pdf_assets import parsed_pdf_rows
from app.core.retrieval.bm25 import BM25Index
from app.core.retrieval.tokenizer import tokenize, tokenize_many
from app.experiments import lab_history
from app.operators.embed_ops import get_embedder
from app.operators.parse_ops import ParseContext
from app.pipeline.index_store import load_index, vector_preview
from app.pipeline.offline import chunk_document, get_index_row, require_pdf
from app.pipeline.online import to_result
from app.pipeline.work_steps import output_documents
from app.schemas.models import Chunk, Document, DocumentPage
from app.storage import db
from app.storage.artifacts import read_json, read_jsonl

DataStage = Literal["pdf", "chunking", "embedding"]
SearchStage = Literal["chunking", "embedding"]


class VersionRef(BaseModel):
    kind: lab_history.HistoryKind
    record_id: str
    filename: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ChunkSource(BaseModel):
    source: VersionRef
    chunk_id: str
    position: int = Field(ge=0, lt=32)


class ParseVersion(BaseModel):
    filename: str
    parse: Step


class ChunkVersion(BaseModel):
    source: VersionRef
    chunking: ChunkingSpec


class EmbedVersion(BaseModel):
    source: VersionRef
    embed: Step
    level: str | None = None


class VersionSearch(BaseModel):
    stage: SearchStage
    source: VersionRef
    question: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=10, ge=1, le=500)
    level: str | None = None
    index: str | None = None


def _ref(stage: DataStage, kind: lab_history.HistoryKind, record_id: str) -> dict:
    return {"stage": stage, "kind": kind, "record_id": record_id}


def _save(stage: DataStage, owner: str, label: str, settings: dict, payload: dict, parents: list[dict],
          record_id: str | None) -> dict:
    inputs = {"scope": "version", "settings": settings, "parents": parents}
    if stage == "pdf":
        inputs["page_count"] = payload["document"].page_count
    elif stage == "chunking":
        inputs["chunk_count"] = len(payload["rows"])
    elif stage == "embedding":
        inputs.update(model=payload["model"], dimension=payload["dim"], vector_count=len(payload["chunk_ids"]))
    record_id = lab_history.save(stage, owner, label, inputs, payload, record_id=record_id)
    return _ref(stage, "version", record_id)


ParseProgress = Callable[[str, int, int], None]


def normalize_parse(step: Step) -> Step:
    op = operators.get("parse", step.op)
    return Step(op=step.op, params=op.parse(step.params).model_dump(mode="json"))


def create_parse(req: ParseVersion, owner: str, *, record_id: str | None = None,
                 progress: ParseProgress | None = None) -> dict:
    path = require_pdf(req.filename)
    op = operators.get("parse", req.parse.op)
    options = op.parse(req.parse.params)
    ctx = ParseContext(progress=lambda done, total: progress("본문 추출 중", done, total)) if progress else None
    document, pages = op.fn(path, options, ctx)
    if not pages:
        raise ValueError("저장할 파싱 결과가 없습니다.")
    results = parsed_pdf_rows(path, pages, extract_links=getattr(options, "extract_links", False),
                             extract_images=getattr(options, "extract_images", False))
    rows = []
    if progress:
        progress("링크·그림 정리 중", 0, len(pages))
    for row in results:
        rows.append(row)
        if progress:
            progress("링크·그림 정리 중", len(rows), len(pages))
    if progress:
        progress("버전 저장 중", len(rows), len(pages))
    return _save("pdf", owner, path.name, {"parse": {"op": req.parse.op, "params": options.model_dump()}},
                 {"document": document, "rows": rows}, [], record_id)


def _public_index(version: str) -> dict:
    row = get_index_row(version)
    if row is None or row["work_id"] is not None or row["status"] != "ready":
        raise KeyError("공유 인덱스 버전을 찾을 수 없습니다.")
    return row


def _archive_paths(version: str) -> list[str]:
    rows = db.query(
        "SELECT path FROM artifacts WHERE category='parsed' AND work_id IS NULL AND substr(path, -?)=? ORDER BY path",
        (len(version) + len("__.jsonl"), f"__{version}.jsonl"),
    )
    return [row["path"] for row in rows]


def archive_pdf_index(record_id: str) -> dict:
    version = record_id.removesuffix(".jsonl").rsplit("__", 1)[-1]
    row = get_index_row(version)
    return row if row and row["work_id"] is None else {}


def _archive_parse(record_id: str) -> tuple[dict, list[dict]]:
    row = db.get_conn().execute(
        "SELECT path FROM artifacts WHERE path=? AND category='parsed' AND work_id IS NULL", (record_id,),
    ).fetchone()
    if row is None:
        raise KeyError("파싱 버전을 찾을 수 없습니다.")
    return archive_pdf_index(record_id), read_jsonl(record_id)


def archive_pdf_document(index: dict, record_id: str) -> dict:
    if not index.get("trace_id"):
        return {}
    # 실제 빌드 당시의 문서 해시·모델 목록을 보존한 파싱 Trace에서 읽는다.
    for stage in db.query(
        "SELECT output_reference FROM stage_traces WHERE trace_id=? AND stage_name='pdf_parsing'",
        (index["trace_id"],), ("output_reference",),
    ):
        output = stage["output_reference"]
        if not isinstance(output, dict):
            continue
        payload = output.get("inline")
        if payload is None and output.get("artifact"):
            try:
                payload = read_json(output["artifact"])
            except FileNotFoundError:
                continue
        if isinstance(payload, dict) and payload.get("artifact") == record_id:
            return payload.get("document") or {}
    return {}


def _parsed(source: VersionRef, owner: str) -> tuple[Document, list[DocumentPage], dict | None]:
    if source.kind == "archive":
        index, rows = _archive_parse(source.record_id)
        document = archive_pdf_document(index, source.record_id)
        if not document:
            raise ValueError("이 보관본에는 원본 문서 정보가 없습니다. 결과는 열 수 있으며 새 청킹에는 문서 파싱 버전을 선택하세요.")
        payload = {"document": document, "rows": rows}
        parse = index["pipeline"].get("parse")
    elif source.kind == "work":
        record = lab_history.work_output("pdf", owner, source.record_id)
        payload, parse = record["payload"], record["config"]
    elif source.kind == "version":
        record = lab_history.saved_output("pdf", owner, source.record_id, version=True)
        payload, parse = record["payload"], record["inputs"]["settings"]["parse"]
    else:
        raise ValueError("문서 전체를 저장한 파싱 버전을 선택하세요.")
    documents = output_documents(payload)
    filename = source.filename or documents[0]["source_file"]
    document = next((doc for doc in documents if doc["source_file"] == filename), None)
    if document is None:
        raise KeyError("파싱 버전에서 문서를 찾을 수 없습니다.")
    pages = [DocumentPage.model_validate(row) for row in payload["rows"] if row["source_file"] == filename]
    return Document.model_validate(document), pages, parse


def chunk_config(chunking: ChunkingSpec) -> PipelineConfig:
    return PipelineConfig.model_validate({
        "chunking": chunking.model_dump(), "indexes": [{"level": chunking.levels[-1].name}],
        "retrieval": [{"name": "search", "retrievers": [{"op": "bm25", "params": {"index": "chunk"}}]}],
    })


CHUNK_PHASES = 3


def create_chunk(req: ChunkVersion, owner: str, *, record_id: str | None = None,
                 progress: ParseProgress | None = None) -> dict:
    if progress:
        progress("파싱 버전 읽는 중", 0, CHUNK_PHASES)
    document, pages, parse = _parsed(req.source, owner)
    config = chunk_config(req.chunking)
    if progress:
        progress("청킹 중", 1, CHUNK_PHASES)
    stream, chunks = chunk_document(document, pages, config)
    if progress:
        progress("버전 저장 중", 2, CHUNK_PHASES)
    result = _save("chunking", owner, document.source_file, {"parse": parse, "chunking": config.chunking.model_dump()},
                   {"source_file": document.source_file, "source_text": stream.text, "rows": chunks},
                   [{"stage": "pdf", **req.source.model_dump()}], record_id)
    if progress:
        progress("완료", CHUNK_PHASES, CHUNK_PHASES)
    return result


def _chunks(source: VersionRef, owner: str) -> list[Chunk]:
    if source.kind == "index":
        return load_index(_public_index(source.record_id)["index_version"]).units
    if source.kind == "work":
        payload = lab_history.work_output("chunking", owner, source.record_id)["payload"]
        rows = payload["rows"]
    elif source.kind in ("preview", "version"):
        record = lab_history.saved_output("chunking", owner, source.record_id, version=source.kind == "version")
        if source.kind == "version":
            rows = record["payload"]["rows"]
        else:
            rows = [row for group in record["payload"]["by_level"].values() for row in group]
    else:
        raise KeyError("청킹 버전을 찾을 수 없습니다.")
    return [Chunk.model_validate(row) for row in rows]


def _select_level(chunks: list[Chunk], level: str | None) -> list[Chunk]:
    if not chunks:
        return []
    if level is None:
        parents = {chunk.level for chunk in chunks if chunk.child_ids}
        level = next((chunk.level for chunk in reversed(chunks) if chunk.level not in parents), chunks[-1].level)
    selected = [chunk for chunk in chunks if chunk.level == level]
    if not selected:
        raise ValueError("이 버전에 선택한 청킹 계층이 없습니다.")
    return selected


def embedding_preview_parents(sources: list[ChunkSource], texts: list[str], owner: str) -> list[dict]:
    records: dict[tuple[str, str], dict[str, str]] = {}
    for item in sources:
        ref = item.source
        key = (ref.kind, ref.record_id)
        if key not in records:
            records[key] = {chunk.chunk_id: chunk.text for chunk in _chunks(ref, owner)}
        if item.position >= len(texts) or records[key].get(item.chunk_id) != texts[item.position]:
            raise ValueError("임베딩 입력이 저장된 청크와 일치하지 않습니다.")
    return [_ref("chunking", kind, record_id) for kind, record_id in records]


EMBED_PHASES = 3


def create_embedding(req: EmbedVersion, owner: str, key: str | None, *, record_id: str | None = None,
                     progress: ParseProgress | None = None) -> dict:
    if progress:
        progress("청킹 버전 읽는 중", 0, EMBED_PHASES)
    chunks = _select_level(_chunks(req.source, owner), req.level)
    if not chunks:
        raise ValueError("임베딩할 청크가 없습니다.")
    options = operators.get("embed", req.embed.op).parse(req.embed.params)
    step = {"op": req.embed.op, "params": options.model_dump()}
    if progress:
        progress("벡터 생성 중", 1, EMBED_PHASES)
    embedder = get_embedder(step["op"], step["params"], openai_api_key=key)
    matrix = np.asarray(embedder.embed_passages([chunk.text for chunk in chunks]), dtype="<f4")
    if matrix.ndim != 2 or matrix.shape[0] != len(chunks) or matrix.shape[1] == 0:
        raise ValueError("임베딩 결과의 행 수 또는 차원이 올바르지 않습니다.")
    if progress:
        progress("버전 저장 중", 2, EMBED_PHASES)
    result = _save("embedding", owner, f"{embedder.name} · {len(chunks)}개", {"embed": step, "level": chunks[0].level},
                   {"model": embedder.name, "dim": matrix.shape[1], "chunk_ids": [chunk.chunk_id for chunk in chunks],
                    "vectors_f32": base64.b64encode(matrix.tobytes()).decode("ascii")},
                   [_ref("chunking", req.source.kind, req.source.record_id)], record_id)
    if progress:
        progress("완료", EMBED_PHASES, EMBED_PHASES)
    return result


def _version_vectors(record: dict, owner: str) -> tuple[np.ndarray, list[Chunk]]:
    payload = record["payload"]
    source = VersionRef.model_validate(record["inputs"]["parents"][0])
    by_id = {chunk.chunk_id: chunk for chunk in _chunks(source, owner)}
    chunks = [by_id[chunk_id] for chunk_id in payload["chunk_ids"]]
    matrix = np.frombuffer(base64.b64decode(payload["vectors_f32"]), dtype="<f4").reshape((len(chunks), payload["dim"]))
    return matrix, chunks


def _page_result(rows: list[dict], page: int, count: int) -> dict:
    row = next((row for row in rows if row["pdf_page"] == page), None)
    if row is None:
        raise KeyError("저장된 쪽을 찾을 수 없습니다.")
    return {"pdf": {"page": page, "page_count": count, "text": row["text"], "printed_page": row.get("printed_page")},
            "rows": [row], "total": 1}


def _index_result(stage: DataStage, version: str, offset: int, limit: int) -> dict:
    index = _public_index(version)
    pipeline = index["pipeline"]
    if stage == "embedding" and index["embedding_dim"]:
        result = vector_preview(version, offset, limit)
        parents = [_ref("chunking", "index", version)]
    elif stage == "chunking":
        units = load_index(version).units
        result = {"rows": units[offset:offset + limit], "total": len(units)}
        parents = [_ref("pdf", "archive", path) for path in _archive_paths(version)]
    else:
        raise KeyError("해당 인덱스의 버전을 찾을 수 없습니다.")
    return {"kind": "index", "settings": pipeline, "parents": parents, "result": result}


def detail(stage: DataStage, owner: str, source: VersionRef, pdf_page: int | None, offset: int, limit: int) -> dict:
    if source.kind == "index":
        return _index_result(stage, source.record_id, offset, limit)
    if source.kind == "version":
        record = lab_history.saved_output(stage, owner, source.record_id, version=True)
        payload, inputs = record["payload"], record["inputs"]
        if stage == "pdf":
            result = _page_result(payload["rows"], pdf_page or 1, payload["document"]["page_count"])
            result["document"] = payload["document"]
        elif stage == "chunking":
            result = {"rows": payload["rows"][offset:offset + limit], "total": len(payload["rows"])}
        else:
            matrix, chunks = _version_vectors(record, owner)
            visible = matrix[offset:offset + limit]
            rows = [{"vector_row": row, "dim": payload["dim"], "head": matrix[row, :8].tolist(),
                     "norm": float(np.linalg.norm(matrix[row])), "embed": {"model": payload["model"]},
                     "chunk": chunks[row], "search_text": chunks[row].text}
                    for row in range(offset, min(offset + limit, len(chunks)))]
            result = {"rows": rows, "total": len(chunks), "similarity": cosine_similarity_matrix(visible, visible).tolist()}
        return {"kind": "version", "settings": inputs["settings"], "parents": inputs["parents"], "result": result}
    response = lab_history.read_run(stage, owner, source.kind, source.record_id, pdf_page, offset, limit,
                                    filename=source.filename)
    if source.kind == "archive" and stage == "pdf":
        index = archive_pdf_index(source.record_id)
        if index:
            response["settings"] = {"parse": index["pipeline"].get("parse")}
            document = archive_pdf_document(index, source.record_id)
            if document:
                response["page_count"] = document["page_count"]
                response["document"] = document
    return response


@lru_cache(maxsize=8)
def _bm25(entries: tuple[tuple[str, str], ...]) -> BM25Index:
    return BM25Index([key for key, _ in entries], tokenize_many([text for _, text in entries]))


def _embedded_search(req: VersionSearch, owner: str, key: str | None) -> tuple[list[dict], str | None]:
    source = req.source
    index_name = None
    if source.kind in ("index", "work"):
        version = (_public_index(source.record_id)["index_version"] if source.kind == "index"
                   else lab_history.work_output("embedding", owner, source.record_id)["payload"]["index_version"])
        index = load_index(version)
        choices = [info for info in index.indexes.values() if info.embedder and any(row is not None for row in info.rows)]
        chosen = next((item for item in choices if item.name == req.index), None) if req.index else (choices[-1] if choices else None)
        if chosen is None:
            raise ValueError("이 버전에 선택한 임베딩 인덱스가 없습니다.")
        index_name = chosen.name
        pairs = [(row, cid) for row, cid in zip(chosen.rows, chosen.chunk_ids) if row is not None]
        row_ids = [row for row, _ in pairs]
        matrix = index.vectors()[row_ids]
        chunks = [index.by_id[cid] for _, cid in pairs]
        step = chosen.embedder
    elif source.kind in ("preview", "version"):
        record = lab_history.saved_output("embedding", owner, source.record_id, version=source.kind == "version")
        if source.kind == "version":
            matrix, chunks = _version_vectors(record, owner)
            step = Step.model_validate(record["inputs"]["settings"]["embed"])
        else:
            matrix = np.asarray(record["payload"]["vectors"], dtype=np.float32)
            chunks = []
            step = Step.model_validate(record["inputs"]["embed"])
        row_ids = list(range(len(matrix)))
    else:
        raise KeyError("임베딩 버전을 찾을 수 없습니다.")

    query = get_embedder(step.op, step.params, openai_api_key=key).embed_query(req.question.strip())
    if query.size != matrix.shape[1]:
        raise ValueError("질문과 저장된 벡터의 차원이 다릅니다. 버전의 모델 설정을 확인하세요.")
    scores = cosine_similarity_matrix(matrix, query[None, :])[:, 0]
    order = np.argsort(-scores, kind="stable")[:req.top_k]
    if chunks:
        hits = [to_result(chunks[i], float(scores[i]), rank, "dense", vector_row=row_ids[i]).model_dump()
                for rank, i in enumerate(order, 1)]
    else:
        hits = [{"chunk_id": f"text-{i + 1}", "section_title": f"입력 텍스트 {i + 1}",
                 "text": record["inputs"]["texts"][i], "score": float(scores[i]),
                 "rank": rank, "retrieval_method": "dense"} for rank, i in enumerate(order, 1)]
    return hits, index_name


SEARCH_PHASES = 2


def search(req: VersionSearch, owner: str, key: str | None, *, record_id: str | None = None,
           progress: ParseProgress | None = None) -> dict:
    question = req.question.strip()
    if not question:
        raise ValueError("질문을 입력하세요.")
    started = time.perf_counter()
    if progress:
        progress("검색 중", 0, SEARCH_PHASES)
    if req.stage == "chunking":
        chunks = _select_level(_chunks(req.source, owner), req.level)
        bm25 = _bm25(tuple((chunk.chunk_id, chunk.text) for chunk in chunks))
        hits = [to_result(chunks[row["idx"]], row["score"], rank, "bm25", row["contributions"]).model_dump()
                for rank, row in enumerate(bm25.search(tokenize(question), req.top_k), 1)]
        settings = {"method": "bm25", "top_k": req.top_k, "level": chunks[0].level if chunks else req.level}
    else:
        hits, index_name = _embedded_search(req, owner, key)
        settings = {"method": "dense", "top_k": req.top_k, "index": index_name}
    ref = _ref(req.stage, req.source.kind, req.source.record_id)
    result = {"question": question, "retrieval": hits, "source": ref, "total_ms": (time.perf_counter() - started) * 1000}
    if progress:
        progress("검색 결과 저장 중", 1, SEARCH_PHASES)
    inputs = {**req.model_dump(), "question": question, "parents": [ref], "settings": settings, "hit_count": len(hits)}
    result["history_id"] = lab_history.save("retrieval", owner, question, inputs, result, record_id=record_id)
    if progress:
        progress("완료", SEARCH_PHASES, SEARCH_PHASES)
    return result
