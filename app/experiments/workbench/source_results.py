"""데이터 탭의 저장 결과를 복사하고, 원래 입력 계보와 벡터를 보존한다."""
from __future__ import annotations

from app.pipeline.document_stream import document_stream
from app.pipeline.page_boundaries import preserve_page_boundaries, stream_document

from dataclasses import dataclass, field
import json

import numpy as np
from sqlalchemy.exc import NoResultFound

from app.config import ChunkingSpec
from app.core.parsing.pymupdf_parser import file_sha256
from app.operators._parsing_provenance import saved_page_record
from app.experiments import chunk_catalog, data_versions, embedding_catalog, lab_history, pdf_catalog
from app.experiments.catalog import page
from app.experiments.data_versions import VersionRef
from app.storage import input_blobs
from app.pipeline import stages
from app.pipeline.chunk_levels import level_stats
from app.pipeline.index_store import load_index
from app.pipeline.offline import parse_summary
from app.pipeline.work_steps import source_pdfs
from app.schemas.models import Chunk, Document, DocumentPage

DATA_STAGES = {"parse": "pdf", "chunking": "chunking", "embed": "embedding"}
CATALOGS = {"parse": pdf_catalog, "chunking": chunk_catalog, "embed": embedding_catalog}


@dataclass
class Snapshot:
    configs: dict = field(default_factory=dict)
    payloads: dict = field(default_factory=dict)
    vectors: dict | None = None
    model: str | None = None
    represent: dict | None = None


def list_sources(work: dict, stage: str, owner: str, offset: int, limit: int, search: str) -> dict:
    if stage not in DATA_STAGES:
        raise NoResultFound("저장된 데이터 결과를 선택할 수 없는 단계입니다.")
    filenames = set(work["state"]["source_files"])
    rows = CATALOGS[stage].catalog_records(owner)

    def compatible(row):
        documents = row.get("documents") or [row.get("filename")]
        return (row["status"] == "done" and row.get("reusable", True)
                and bool(documents) and set(documents) <= filenames)

    return page(rows, offset=offset, limit=limit, search=search, keep=compatible,
                searchable=lambda row: (row.get(key) for key in ("alias", "filename", "version", "model", "method")))


def _parsed(ref: VersionRef, owner: str) -> Snapshot:
    document, pages, config = data_versions._parsed(ref, owner)
    metadata = None
    if ref.kind == "version":
        record = lab_history.saved_output("pdf", owner, ref.record_id, version=True)
        payload = record["payload"]
        metadata = record["inputs"].get("import_metadata")
    elif ref.kind == "work":
        payload = lab_history.work_output("pdf", owner, ref.record_id)["payload"]
    else:
        payload = {"rows": data_versions._archive_parse(ref.record_id)[1]}
    audited = {page.pdf_page: page for page in pages}
    rows = [saved_page_record(audited[row["pdf_page"]], row) for row in payload["rows"]
            if row["source_file"] == document.source_file]
    if not config:
        raise ValueError("파싱 설정을 확인할 수 없는 결과입니다.")
    config = _document_config(stages.normalize("parse", config), {document.source_file})
    imports = list(payload.get("source_imports", []))
    source = {"source": {**ref.model_dump(), "filename": document.source_file}}
    if metadata is not None:
        source["import_metadata"] = metadata
    if source not in imports:
        imports.append(source)
    return Snapshot({"parse": config}, {"parse": {
        "documents": [document.model_dump()], "rows": rows, "source_imports": imports}})


def _parse_parent(ref: VersionRef, owner: str) -> Snapshot:
    # 청킹 결과의 원래 파싱을 읽는다. 작업의 현재 결과로 대체하지 않는다.
    if ref.kind == "work":
        record = lab_history.work_output("chunking", owner, ref.record_id)
        parent = record["inputs"].get("parse")
        if not parent:
            raise ValueError("원래 파싱 결과를 찾을 수 없습니다.")
        saved = lab_history.work_output("pdf", owner, parent)
        snapshots = [_parsed(VersionRef(kind="work", record_id=parent, filename=doc["source_file"]), owner)
                     for doc in saved["payload"]["documents"]]
    elif ref.kind == "version":
        record = lab_history.saved_output("chunking", owner, ref.record_id, version=True)
        snapshots = [_parsed(VersionRef.model_validate(parent), owner) for parent in record["inputs"]["parents"]]
    elif ref.kind == "index":
        data_versions._public_index(ref.record_id)
        snapshots = [_parsed(VersionRef(kind="archive", record_id=path), owner)
                     for path in data_versions._archive_paths(ref.record_id)]
    else:
        raise NoResultFound("청킹 결과를 찾을 수 없습니다.")
    return _merge(snapshots)


def _chunked(ref: VersionRef, owner: str) -> Snapshot:
    snapshot = _parse_parent(ref, owner)
    if ref.kind == "work":
        record = lab_history.work_output("chunking", owner, ref.record_id)
        config, payload = record["config"], record["payload"]
    elif ref.kind == "version":
        record = lab_history.saved_output("chunking", owner, ref.record_id, version=True)
        config = record["inputs"]["settings"]["chunking"]
        payload = {"rows": record["payload"]["rows"]}
    else:
        index = load_index(ref.record_id)
        config, payload = index.pipeline["chunking"], {"rows": [row.model_dump() for row in index.units]}
    names = {doc["source_file"] for doc in snapshot.payloads["parse"]["documents"]}
    snapshot.configs["chunking"] = _document_config(stages.normalize("chunking", config), names)
    if "documents" not in payload:
        documents = []
        spec = ChunkingSpec.model_validate(config)
        for raw in snapshot.payloads["parse"]["documents"]:
            document = Document.model_validate(raw)
            pages = [DocumentPage.model_validate(row) for row in snapshot.payloads["parse"]["rows"]
                     if row["source_file"] == document.source_file]
            stream = document_stream(document, pages, spec)
            documents.append(stream_document(stream))
        payload["documents"] = documents
    payload = {**payload, "documents": preserve_page_boundaries(
        payload["documents"], snapshot.payloads["parse"], ChunkingSpec.model_validate(config))}
    snapshot.payloads["chunking"] = payload
    return snapshot


def _embedded(ref: VersionRef, owner: str) -> Snapshot:
    if ref.kind == "version":
        record = lab_history.saved_output("embedding", owner, ref.record_id, version=True)
        snapshot = _chunked(VersionRef.model_validate(record["inputs"]["parents"][0]), owner)
        matrix, chunks = data_versions._version_vectors(record, owner)
        snapshot.configs["embed"] = stages.normalize("embed", record["inputs"]["settings"]["embed"])
        snapshot.model = record["payload"]["model"]
        snapshot.represent = {"op": "text", "params": {"section_path": False}}
    elif ref.kind in ("work", "index"):
        if ref.kind == "work":
            record = lab_history.work_output("embedding", owner, ref.record_id)
            snapshot = _chunked(VersionRef(kind="work", record_id=record["inputs"]["chunking"]), owner)
            index = load_index(record["payload"]["index_version"])
        else:
            snapshot = _chunked(ref, owner)
            index = load_index(ref.record_id)
        info = index.indexes[index.primary_index()]
        if len(index.indexes) != 1 or not info.embedder or info.represent.op != "text":
            raise ValueError("단계별 작업에는 본문을 임베딩한 단일 인덱스 결과를 선택하세요.")
        pairs = [(cid, row) for cid, row in zip(info.chunk_ids, info.rows) if row is not None]
        chunks = [index.by_id[cid] for cid, _ in pairs]
        matrix = index.vectors()[[row for _, row in pairs]]
        snapshot.configs["embed"] = stages.normalize("embed", info.embedder.model_dump())
        snapshot.represent = info.represent.model_dump()
        # manifest의 모델명은 hash/sentence-transformers 등 실제 임베더 이름을 보존한다.
        from app.storage.artifacts import read_json
        manifest = read_json(f"indexes/{index.index_version}/manifest.json")
        snapshot.model = manifest["indexes"][info.name]["model"]
    else:
        raise NoResultFound("임베딩 결과를 찾을 수 없습니다.")
    leaf = snapshot.configs["chunking"]["levels"][-1]["name"]
    expected = {row["chunk_id"] for row in snapshot.payloads["chunking"]["rows"] if row["level"] == leaf}
    if not chunks or {row.chunk_id for row in chunks} != expected:
        raise ValueError("마지막 청킹 계층 전체를 임베딩한 결과를 선택하세요.")
    if matrix.ndim != 2 or not matrix.shape[1] or not np.isfinite(matrix).all():
        raise ValueError("저장된 임베딩 벡터가 올바르지 않습니다.")
    snapshot.vectors = {chunk.chunk_id: vector for chunk, vector in zip(chunks, matrix)}
    return snapshot


def _merge(snapshots: list[Snapshot]) -> Snapshot:
    if not snapshots:
        raise ValueError("저장된 결과를 한 개 이상 선택하세요.")
    combined = Snapshot()
    seen = set()
    for snapshot in snapshots:
        names = {row["source_file"] for row in snapshot.payloads["parse"]["documents"]}
        if seen & names:
            raise ValueError("PDF마다 결과를 한 개씩 선택하세요. 같은 PDF가 중복되었습니다.")
        seen.update(names)
        for stage, config in snapshot.configs.items():
            combined.configs[stage] = _merge_config(combined.configs[stage], config) if stage in combined.configs else config
        for stage, payload in snapshot.payloads.items():
            target = combined.payloads.setdefault(stage, {"documents": [], "rows": []})
            target["documents"].extend(payload["documents"])
            target["rows"].extend(payload["rows"])
            for source in payload.get("source_imports", []):
                imports = target.setdefault("source_imports", [])
                if source not in imports:
                    imports.append(source)
        if snapshot.vectors is not None:
            if combined.model is not None and combined.model != snapshot.model:
                raise ValueError("서로 다른 모델의 임베딩 결과를 함께 사용할 수 없습니다.")
            combined.model = snapshot.model
            if combined.represent is not None and combined.represent != snapshot.represent:
                raise ValueError("색인 본문을 만드는 설정이 다른 임베딩 결과는 함께 사용할 수 없습니다.")
            combined.represent = snapshot.represent
            if combined.vectors is None:
                combined.vectors = {}
            combined.vectors.update(snapshot.vectors)
    if combined.vectors and len({vector.shape for vector in combined.vectors.values()}) != 1:
        raise ValueError("선택한 임베딩 결과의 벡터 차원이 다릅니다.")
    return combined


def _document_config(value, names: set[str]):
    """직접 입력 JSON은 선택한 문서의 항목만 남긴다. 다른 문서의 입력과 안전하게 합칠 수 있다."""
    if isinstance(value, list):
        return [_document_config(item, names) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: _document_config(item, names) for key, item in value.items()}
    ref = _manual_ref(value)
    if ref:
        content = json.loads(input_blobs.get(ref))
        for key in ("pages", "chunks"):
            if key in content:
                content[key] = [row for row in content[key] if row["source_file"] in names]
        params = {key: item for key, item in result["params"].items() if key != "content"}
        result["params"] = {**params, "content_ref": input_blobs.put(json.dumps(content, ensure_ascii=False))}
    return result


def _manual_ref(value: dict) -> dict | None:
    """직접 입력 설정의 원문 참조. 예전 형식(원문이 params.content 에 그대로 있는 설정)이면 저장하고 참조를 만든다."""
    if value.get("op") != "manual":
        return None
    return input_blobs.externalize(value)["params"].get("content_ref")


def _merge_config(left, right):
    if left == right:
        return left
    if isinstance(left, dict) and isinstance(right, dict) and left.keys() == right.keys():
        if left.get("op") == right.get("op") == "manual":
            a, b = input_blobs.externalize(left)["params"], input_blobs.externalize(right)["params"]
            if "content_ref" in a and "content_ref" in b and {key: value for key, value in a.items() if key != "content_ref"} == {
                key: value for key, value in b.items() if key != "content_ref"
            }:
                first, second = json.loads(input_blobs.get(a["content_ref"])), json.loads(input_blobs.get(b["content_ref"]))
                key = "pages" if "pages" in first else "chunks"
                merged = input_blobs.put(json.dumps({key: first[key] + second[key]}, ensure_ascii=False))
                return {**left, "params": {**a, "content_ref": merged}}
        return {key: _merge_config(left[key], right[key]) for key in left}
    if isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
        return [_merge_config(a, b) for a, b in zip(left, right)]
    raise ValueError("함께 사용할 PDF 결과의 단계 설정이 다릅니다. 같은 설정으로 만든 결과를 선택하세요.")


def load_saved(stage: str, refs: list[VersionRef], owner: str) -> Snapshot:
    """계정이 접근 가능한 저장 결과를 읽는다. 특정 작업에 연결하지 않는다."""
    if stage not in DATA_STAGES:
        raise ValueError("이 단계에서는 데이터 탭의 저장 결과를 사용할 수 없습니다.")
    reader = {"parse": _parsed, "chunking": _chunked, "embed": _embedded}[stage]
    return _merge([reader(ref, owner) for ref in refs])


def load(work: dict, stage: str, refs: list[VersionRef], owner: str) -> Snapshot:
    snapshot = load_saved(stage, refs, owner)
    pdfs = {path.name: path for path in source_pdfs(work)}
    documents = snapshot.payloads["parse"]["documents"]
    if {doc["source_file"] for doc in documents} != set(pdfs):
        raise ValueError("이 작업에서 선택한 모든 PDF의 결과를 한 개씩 선택하세요.")
    for document in documents:
        if document["sha256"] != file_sha256(pdfs[document["source_file"]]):
            raise ValueError("저장된 결과의 원본 PDF가 현재 파일과 다릅니다. 새 결과를 만들어 선택하세요.")
    return snapshot


def summary(stage: str, payload: dict) -> dict:
    if stage == "chunking":
        chunks = [Chunk.model_validate(row) for row in payload["rows"]]
        return {"chunks": len(chunks), "levels": level_stats(chunks),
                "documents": [doc["source_file"] for doc in payload["documents"]]}
    documents = {}
    for raw in payload["documents"]:
        document = Document.model_validate(raw)
        pages = [DocumentPage.model_validate(row) for row in payload["rows"] if row["source_file"] == document.source_file]
        documents[document.source_file] = parse_summary(document, pages)
    return next(iter(documents.values())) if len(documents) == 1 else {"pages": len(payload["rows"]), "documents": documents}
