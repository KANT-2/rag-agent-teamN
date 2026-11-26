"""Catalog document embeddings and read their saved vectors without recomputing them."""
from __future__ import annotations

from sqlalchemy import exists, or_, select
from app.storage.models import Artifact, IndexVersionRecord, LabRun, RagWork, WorkOutput
from app.experiments import version_aliases
from app.experiments.catalog import version_jobs

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np

from app import operators
from app.config import Step, get_settings
from sqlalchemy.exc import NoResultFound
from app.experiments import data_versions, lab_history
from app.experiments.catalog import newest_first, page
from app.experiments.data_versions import EmbedVersion, VersionRef
from app.pipeline import index_store
from app.storage import db
from app.storage.artifacts import read_json
from app.storage.status import IndexStatus, JobStatus

EmbeddingKind = Literal["version", "work", "index"]


def _saved_rows(owner: str, record_id: str | None = None) -> list[dict]:
    records = []
    for job in version_jobs("embedding", owner, record_id):
        inputs = job["inputs"] or {}
        settings = inputs.get("settings") or {}
        records.append({"kind": "version", "record_id": job["job_id"], "label": job["label"],
            "created_at": job["created_at"], "created_by": job["created_by"],
            "status": job["status"], "progress": job["progress"], "error": job["error"],
            "embed": settings.get("embed", job["payload"]["embed"]), "level": settings.get("level", job["payload"].get("level")),
            "parents": inputs.get("parents", [job["payload"]["source"]]), "actual_model": inputs.get("model"),
            "dimension": inputs.get("dimension"), "vector_count": inputs.get("vector_count")})
    return records


def _chunk_documents(owner: str) -> dict[tuple[str, str], list[str]]:
    documents = {("version", row["record_id"]): [row["label"]] for row in db.rows(
        select(LabRun.record_id, LabRun.label).where(LabRun.stage == "chunking")) if row["label"]}
    for row in db.rows(select(WorkOutput.attempt_id, WorkOutput.summary["documents"].label("documents"), RagWork.source_file)
        .join(RagWork, RagWork.work_id == WorkOutput.work_id).where(WorkOutput.stage == "chunking")):
        documents[("work", row["attempt_id"])] = row["documents"] or [row["source_file"]]
    return documents


@lru_cache(maxsize=128)
def _manifest(db_path: Path, index_version: str, updated_at: str | None) -> dict:
    if updated_at is None:
        return {}
    try:
        return read_json(f"indexes/{index_version}/manifest.json")
    except FileNotFoundError:
        return {}


def _index_metadata(owner: str, record_id: str | None = None) -> list[dict]:
    fields = (IndexVersionRecord.index_version, IndexVersionRecord.pipeline, IndexVersionRecord.embedding_dim,
              Artifact.updated_at.label("manifest_updated"))
    manifest_path = "indexes/" + IndexVersionRecord.index_version + "/manifest.json"
    shared = select(*fields, IndexVersionRecord.created_at, IndexVersionRecord.created_by).outerjoin(Artifact, Artifact.path == manifest_path).where(
        IndexVersionRecord.work_id.is_(None), IndexVersionRecord.status == IndexStatus.READY, IndexVersionRecord.embedding_dim > 0,
        exists(select(Artifact.path).where(Artifact.path == "indexes/" + IndexVersionRecord.index_version + "/vectors.npy",
                                          Artifact.work_id.is_(None))).correlate_except(Artifact))
    work = select(*fields, WorkOutput.started_at.label("created_at"), RagWork.owner.label("created_by"), WorkOutput.attempt_id, RagWork.source_file,
        WorkOutput.inputs["chunking"].as_string().label("chunk_version")).select_from(WorkOutput)        .join(RagWork, RagWork.work_id == WorkOutput.work_id)        .join(IndexVersionRecord, IndexVersionRecord.index_version == WorkOutput.payload["index_version"].as_string())        .outerjoin(Artifact, Artifact.path == manifest_path).where(WorkOutput.stage == "embed",
            IndexVersionRecord.status == IndexStatus.READY, IndexVersionRecord.embedding_dim > 0,
            or_(IndexVersionRecord.work_id.is_(None), IndexVersionRecord.work_id == WorkOutput.work_id))
    if record_id is not None:
        shared = shared.where(IndexVersionRecord.index_version == record_id)
        work = work.where(WorkOutput.attempt_id == record_id)
    return [dict(row, kind="index", record_id=row["index_version"], source_file=None, chunk_version=row["index_version"])
            for row in db.rows(shared)] + [dict(row, kind="work", record_id=row["attempt_id"]) for row in db.rows(work)]


def _source_ref(parent: dict) -> dict:
    return {"kind": parent["kind"], "record_id": parent["record_id"]}


def _chunk_sizes() -> dict:
    def size(config):
        return next((step.get('params',{}).get('size') for level in reversed((config or {}).get('levels',[])) for step in reversed(level.get('steps',[])) if step.get('params',{}).get('size')),None)
    sizes={('work',row['attempt_id']):size(row['config']) for row in db.rows(select(WorkOutput.attempt_id,WorkOutput.config).where(WorkOutput.stage=='chunking'))}
    for row in db.rows(select(LabRun.record_id,LabRun.inputs['settings']['chunking'].label('config')).where(LabRun.stage=='chunking')):
        sizes[('version',row['record_id'])]=size(row['config'])
    return sizes


def catalog_records(owner: str, record_id: str | None = None) -> list[dict]:
    chunk_documents = _chunk_documents(owner)
    chunk_sizes = _chunk_sizes()
    chunk_documents.update({
        ("index", row["index_version"]): _manifest(
            get_settings().db_path, row["index_version"], row.get("manifest_updated")
        ).get("documents") or []
        for row in db.rows(select(IndexVersionRecord.index_version, Artifact.updated_at.label("manifest_updated"))
            .outerjoin(Artifact, Artifact.path == "indexes/" + IndexVersionRecord.index_version + "/manifest.json")
            .where(IndexVersionRecord.work_id.is_(None), IndexVersionRecord.status == IndexStatus.READY))
    })
    records = []
    for row in _saved_rows(owner, record_id):
        parents = [_source_ref(parent) for parent in (row["parents"] or [])]
        documents = list(dict.fromkeys(
            filename for source in parents for filename in chunk_documents.get((source["kind"], source["record_id"]), [])
        ))
        embed = row["embed"] or {}
        model = row["actual_model"] or embed.get("params", {}).get("model")
        records.append({
            **row, 'chunk_size':next((chunk_sizes.get((parent['kind'],parent['record_id'])) for parent in parents if chunk_sizes.get((parent['kind'],parent['record_id']))),None), "source": parents[0] if len(parents) == 1 else None, "sources": parents,
            "documents": documents, "filename": ", ".join(documents),
            "providers": [embed["op"]] if embed.get("op") else [],
            "version": row["record_id"], "model": model, "models": [model] if model else [], "provider": embed.get("op"),
        })
    for row in _index_metadata(owner, record_id):
        manifest = _manifest(get_settings().db_path, row["index_version"], row.get("manifest_updated"))
        indexes = manifest.get("indexes") or {}
        embeds = [item for item in row["pipeline"].get("indexes", []) if item.get("embedder")]
        models = list(dict.fromkeys(filter(None, (
            indexes.get(item["name"], {}).get("model") or item["embedder"].get("params", {}).get("model")
            for item in embeds
        ))))
        counts = [value["n"] for value in indexes.values() if value.get("n") is not None]
        chunk_version = row["chunk_version"]
        source = {"kind": row["kind"], "record_id": chunk_version} if chunk_version else None
        documents = manifest.get("documents") or ([row["source_file"]] if row["source_file"] else [])
        records.append({
            "kind": row["kind"], "record_id": row["record_id"], "version": row["record_id"], "source": source,
            "sources": [source] if source else [], "documents": documents, "filename": ", ".join(documents),
            "model": ", ".join(models) or None, "models": models,
            "providers": list(dict.fromkeys(item["embedder"]["op"] for item in embeds)),
            "provider": embeds[0]["embedder"]["op"] if len(embeds) == 1 else None,
            "embed": embeds[0]["embedder"] if len(embeds) == 1 else None,
            "indexes": [item["name"] for item in embeds if not indexes or indexes.get(item["name"], {}).get("n")],
            "level": embeds[0]["level"] if len(embeds) == 1 else None,
            "chunk_size":next((step.get('params',{}).get('size') for level in reversed(row['pipeline'].get('chunking',{}).get('levels',[])) for step in reversed(level.get('steps',[])) if step.get('params',{}).get('size')),None),
            "dimension": row["embedding_dim"], "vector_count": sum(counts) if counts else None,
            "created_at": row["created_at"], "created_by": row["created_by"],
            "status": JobStatus.DONE, "progress": None, "error": None,
        })
    return version_aliases.attach(newest_first(records), owner, "embedding")


def local_only(record: dict) -> bool:
    providers = record.get("providers") or [record.get("provider") or (record.get("embed") or {}).get("op")]
    return bool(providers) and all(provider in {"sentence_transformers", "hash"} for provider in providers)


def list_versions(owner: str, *, offset: int, limit: int, search: str = "", grouped: bool = False, model: str | None = None,
                  status: JobStatus | None = None, free_only: bool = False, created_after: datetime | None = None,
                  created_before: datetime | None = None) -> dict:
    rows = catalog_records(owner)
    result = page(rows, group_stage="embedding" if grouped else None, offset=offset, limit=limit, search=search, status=status, created_after=created_after,
                  created_before=created_before,
                  searchable=lambda row: (row["filename"], row["model"], row["version"], row.get("label"),
                                          *(source["record_id"] for source in row["sources"])),
                  keep=lambda row: (not model or model in row["models"]) and (not free_only or local_only(row)))
    return {**result, "models": sorted({name for row in rows for name in row["models"]})}


def _normalized(step: Step) -> dict:
    return operators.get("embed", step.op).parse(step.params).model_dump(mode="json")


def same_settings(req: EmbedVersion, owner: str) -> dict:
    wanted = _normalized(req.embed)
    source = req.source.model_dump()
    candidates = [
        row for row in catalog_records(owner)
        if row["status"] == JobStatus.DONE and row["kind"] == "version" and row["source"] == source
        and row["provider"] == req.embed.op
    ]
    if not candidates:
        return {"records": [], "selected": None}
    level = req.level
    if level is None:
        chunks = data_versions._select_level(data_versions._chunks(req.source, owner), None)
        level = chunks[0].level if chunks else None
    matches = []
    for row in candidates:
        if row["level"] != level:
            continue
        try:
            same = _normalized(Step.model_validate(row["embed"])) == wanted
        except (NoResultFound, ValueError):
            continue
        if same:
            matches.append(row)
    return {"records": matches, "selected": matches[0] if matches else None}


def result(owner: str, source: VersionRef, offset: int, limit: int, vector_row: int | None) -> dict:
    record = next((row for row in catalog_records(owner, source.record_id)
                   if row["kind"] == source.kind and row["status"] == JobStatus.DONE), None)
    if record is None:
        raise NoResultFound("저장된 임베딩 결과를 찾을 수 없습니다.")
    if source.kind == "version":
        saved = lab_history.saved_output("embedding", owner, source.record_id, version=True)
        matrix, chunks = data_versions._version_vectors(saved, owner)
    else:
        metadata = next(row for row in _index_metadata(owner, source.record_id) if row["kind"] == source.kind)
        index = index_store.load_index(metadata["index_version"])
        matrix = index.vectors()
        manifest = _manifest(get_settings().db_path, metadata["index_version"], metadata.get("manifest_updated"))
        indexes = manifest.get("indexes") or {}
        chunks = None

    if vector_row is not None:
        if vector_row >= len(matrix):
            raise NoResultFound("벡터 행을 찾을 수 없습니다.")
        return {"vector_row": vector_row, "values": matrix[vector_row].tolist()}

    positions = range(offset, min(offset + limit, len(matrix)))
    if source.kind in ("index", "work"):
        original_rows = index_store._vector_provenance(index, matrix, positions)
    else:
        original_rows = [None] * len(positions)

    def row_at(position: int, original: dict | None) -> dict:
        vector = matrix[position]
        details = {
            "vector_row": position, "dimension": len(vector), "head": vector[:8].tolist(),
            "norm": float(np.linalg.norm(vector)), "model": record["model"], "chunk": None, "text": None,
        }
        if chunks is not None:
            details["chunk"] = chunks[position].model_dump(mode="json")
            details["text"] = chunks[position].text
        elif original:
            details.update({
                "index": original["index"], "chunk": original["chunk"], "text": original["search_text"],
                "model": indexes.get(original["index"], {}).get("model") or original["embed"]["model"],
            })
        return details

    rows = [row_at(position, original) for position, original in zip(positions, original_rows)]
    return {"record": record, "rows": rows, "total": len(matrix)}
