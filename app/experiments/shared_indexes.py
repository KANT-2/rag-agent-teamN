"""저장한 임베딩을 다시 계산하지 않고 공유 인덱스로 만든다."""
from __future__ import annotations

from pydantic import Field, model_validator

from app.config import PipelineConfig, stable_hash
from app.core.parsing.pymupdf_parser import file_sha256
from app.experiments import embedding_catalog, version_aliases
from app.experiments.catalog import page
from app.experiments.data_versions import NamedVersion, VersionRef
from app.experiments.workbench import source_results
from app.pipeline.offline import PreparedChunks, build_index, dataset_version, require_pdf
from app.schemas.models import Chunk
from app.storage import db
from app.storage.artifacts import read_json, write_json
from app.workers import queue


class SharedIndexRequest(NamedVersion):
    sources: list[VersionRef] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def private_results(self):
        if any(ref.kind not in {"version", "work"} for ref in self.sources):
            raise ValueError("공유할 개인 임베딩 버전을 선택하세요. 공유 인덱스는 이미 모든 사용자가 볼 수 있습니다.")
        return self


def list_sources(owner: str, *, offset: int, limit: int, search: str) -> dict:
    rows = embedding_catalog.catalog_records(owner)
    return page(rows, offset=offset, limit=limit, search=search,
                searchable=lambda row: (row.get("filename"), row.get("model"), row.get("version")),
                keep=lambda row: row["kind"] in {"version", "work"} and row["status"] == "done")


def _snapshot(req: SharedIndexRequest, owner: str):
    return saved_sources(req.sources, owner)


def saved_sources(sources: list[VersionRef], owner: str):
    """저장한 임베딩 결과들(문서마다 하나)과 그 원본 PDF 경로. 원본이 바뀌었으면 ValueError."""
    snapshot = source_results.load_saved("embed", sources, owner)
    documents = snapshot.payloads["parse"]["documents"]
    paths = [require_pdf(document["source_file"]) for document in documents]
    for document, path in zip(documents, paths):
        if document["sha256"] != file_sha256(path):
            raise ValueError("저장한 결과의 원본 PDF가 현재 파일과 다릅니다. 새 결과를 선택하세요.")
    return snapshot, paths


def source_pipeline(snapshot) -> dict:
    """저장한 결과로 만들 인덱스의 설정 {parse, chunking, indexes}."""
    return {
        "parse": snapshot.configs["parse"], "chunking": snapshot.configs["chunking"],
        "indexes": [{"name": "chunk", "level": snapshot.configs["chunking"]["levels"][-1]["name"],
                     "represent": snapshot.represent, "embedder": snapshot.configs["embed"]}],
    }


def enqueue(req: SharedIndexRequest, owner: str) -> dict:
    # 접근 권한·중복 문서·모델·원본 SHA를 큐에 넣기 전에 확인한다.
    _snapshot(req, owner)
    return queue.enqueue(queue.BUILD_INDEX, {"source_versions": req.model_dump(mode="json")}, owner,
                         progress=queue.progress_value("공유 인덱스 생성 대기 중"))


def build(req: SharedIndexRequest, owner: str, progress) -> dict:
    snapshot, paths = _snapshot(req, owner)
    config = PipelineConfig.model_validate(source_pipeline(snapshot))
    chunks = snapshot.payloads["chunking"]
    signature = stable_hash((owner, [ref.model_dump(mode="json") for ref in req.sources]), 32)
    prepared = PreparedChunks(
        attempt_id=f"shared_{signature}", source_version=dataset_version(paths),
        units=[Chunk.model_validate(row) for row in chunks["rows"]], documents=chunks["documents"],
        vectors=snapshot.vectors, model=snapshot.model, parsed=snapshot.payloads["parse"],
    )
    result = build_index(config, created_by=owner, pdfs=paths, progress=progress, prepared=prepared, work_id=None)
    with db.transaction():
        path = f"indexes/{result.index_version}/manifest.json"
        manifest = read_json(path)
        manifest["source_versions"] = [ref.model_dump(mode="json") for ref in req.sources]
        write_json(path, manifest, work_id=None)
        if req.alias.strip():
            for stage in ("chunking", "embedding"):
                version_aliases.save(owner, stage, {"kind": "index", "record_id": result.index_version}, req.alias.strip())
    return {"index_version": result.index_version, "chunks": result.chunk_count}
