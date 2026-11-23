"""Catalog document embeddings and read their saved vectors without recomputing them."""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np

from app import operators
from app.config import Step, get_settings
from app.experiments import data_versions, lab_history
from app.experiments.data_versions import EmbedVersion, VersionRef
from app.pipeline import index_store
from app.storage import db
from app.storage.artifacts import read_json

EmbeddingKind = Literal["version", "work", "index", "preview"]
EmbeddingStatus = Literal["queued", "running", "done", "failed"]


def _saved_rows(owner: str, record_id: str | None = None) -> list[dict]:
    return db.query(f"""
        SELECT CASE WHEN {lab_history.DOCUMENT_VERSION} THEN 'version' ELSE 'preview' END AS kind,
               record_id, label, COALESCE(j.created_at, lab_runs.created_at) AS created_at,
               COALESCE(j.status, 'done') AS status, j.progress, j.error,
               COALESCE(json_extract(inputs, '$.settings.embed'), json_extract(inputs, '$.embed')) AS embed,
               json_extract(inputs, '$.settings.level') AS level, json_extract(inputs, '$.parents') AS parents,
               COALESCE(json_extract(inputs, '$.model'), json_extract(payload, '$.model')) AS actual_model,
               COALESCE(json_extract(inputs, '$.dimension'), json_extract(payload, '$.dim')) AS dimension,
               COALESCE(json_extract(inputs, '$.vector_count'), json_array_length(payload, '$.chunk_ids'),
                        json_array_length(inputs, '$.texts')) AS vector_count
          FROM lab_runs LEFT JOIN data_version_jobs j
            ON j.job_id=lab_runs.record_id AND j.owner=lab_runs.owner AND j.stage=lab_runs.stage
         WHERE lab_runs.owner=? AND lab_runs.stage='embedding' AND {lab_history.VISIBLE_PREVIEW}
           AND (? IS NULL OR record_id=?)
        UNION ALL
        SELECT 'version', job_id, NULL, created_at, status, progress, error,
               json_extract(request, '$.embed'), json_extract(request, '$.level'),
               json_array(json_extract(request, '$.source')), NULL, NULL, NULL
          FROM data_version_jobs j
         WHERE owner=? AND stage='embedding' AND (? IS NULL OR job_id=?)
           AND NOT EXISTS (
               SELECT 1 FROM lab_runs l WHERE l.record_id=j.job_id AND l.owner=j.owner AND l.stage=j.stage
           )
        """, (owner, record_id, record_id, owner, record_id, record_id), ("progress", "embed", "parents"))


def _chunk_documents(owner: str) -> dict[tuple[str, str], list[str]]:
    rows = db.query(f"""
        SELECT CASE WHEN {lab_history.DOCUMENT_VERSION} THEN 'version' ELSE 'preview' END AS kind,
               record_id, COALESCE(json_extract(inputs, '$.filename'), label) AS filename, NULL AS documents
          FROM lab_runs
         WHERE owner=? AND stage='chunking' AND {lab_history.VISIBLE_PREVIEW}
        UNION ALL
        SELECT 'work', o.attempt_id, w.source_file, json_extract(o.summary, '$.documents')
          FROM rag_work_outputs o JOIN rag_work w USING(work_id)
         WHERE w.owner=? AND o.stage='chunking'
        """, (owner, owner), ("documents",))
    return {(row["kind"], row["record_id"]): row["documents"] or [row["filename"]]
            for row in rows if row["documents"] or row["filename"]}


@lru_cache(maxsize=128)
def _manifest(db_path: Path, index_version: str, updated_at: str | None) -> dict:
    if updated_at is None:
        return {}
    try:
        return read_json(f"indexes/{index_version}/manifest.json")
    except FileNotFoundError:
        return {}


def _manifest_for(row: dict) -> dict:
    return _manifest(get_settings().db_path, row["index_version"], row.get("manifest_updated"))


def _index_metadata(owner: str, record_id: str | None = None) -> list[dict]:
    return db.query("""
        SELECT i.index_version, i.pipeline, i.embedding_dim, i.created_at,
               a.updated_at AS manifest_updated, 'index' AS kind, i.index_version AS record_id,
               NULL AS source_file, i.index_version AS chunk_version
          FROM index_versions i LEFT JOIN artifacts a ON a.path='indexes/' || i.index_version || '/manifest.json'
         WHERE i.work_id IS NULL AND i.status='ready' AND i.embedding_dim > 0
           AND (? IS NULL OR i.index_version=?)
           AND EXISTS (SELECT 1 FROM artifacts WHERE path='indexes/' || i.index_version || '/vectors.npy'
                       AND work_id IS NULL)
        UNION ALL
        SELECT i.index_version, i.pipeline, i.embedding_dim, COALESCE(o.started_at, o.completed_at),
               a.updated_at, 'work', o.attempt_id, w.source_file, json_extract(o.inputs, '$.chunking')
          FROM rag_work_outputs o JOIN rag_work w USING(work_id)
          JOIN index_versions i ON i.index_version=json_extract(o.payload, '$.index_version')
          LEFT JOIN artifacts a ON a.path='indexes/' || i.index_version || '/manifest.json'
         WHERE w.owner=? AND o.stage='embed' AND i.status='ready' AND i.embedding_dim > 0
           AND (? IS NULL OR o.attempt_id=?) AND (i.work_id IS NULL OR i.work_id=o.work_id)
        """, (record_id, record_id, owner, record_id, record_id), ("pipeline",))


def _source_ref(parent: dict) -> dict:
    return {"kind": parent["kind"], "record_id": parent["record_id"]}


def _catalog(owner: str, record_id: str | None = None) -> list[dict]:
    chunk_documents = _chunk_documents(owner)
    chunk_documents.update({
        ("index", row["index_version"]): _manifest_for(row).get("documents") or []
        for row in db.query("""
            SELECT i.index_version, a.updated_at AS manifest_updated
              FROM index_versions i LEFT JOIN artifacts a ON a.path='indexes/' || i.index_version || '/manifest.json'
             WHERE i.work_id IS NULL AND i.status='ready'
            """)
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
            **row, "source": parents[0] if len(parents) == 1 else None, "sources": parents,
            "documents": documents, "filename": ", ".join(documents) or ("텍스트 비교" if row["kind"] == "preview" else ""),
            "version": row["record_id"], "model": model, "models": [model] if model else [], "provider": embed.get("op"),
        })
    for row in _index_metadata(owner, record_id):
        manifest = _manifest_for(row)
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
            "provider": embeds[0]["embedder"]["op"] if len(embeds) == 1 else None,
            "embed": embeds[0]["embedder"] if len(embeds) == 1 else None,
            "indexes": [item["name"] for item in embeds if not indexes or indexes.get(item["name"], {}).get("n")],
            "level": embeds[0]["level"] if len(embeds) == 1 else None,
            "dimension": row["embedding_dim"], "vector_count": sum(counts) if counts else None,
            "created_at": row["created_at"], "status": "done", "progress": None, "error": None,
        })
    return sorted(records, key=lambda row: (row["created_at"] or "", row["record_id"]), reverse=True)


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def list_versions(owner: str, *, offset: int, limit: int, search: str = "", model: str | None = None,
                  status: EmbeddingStatus | None = None, reusable: bool = False,
                  created_after: datetime | None = None, created_before: datetime | None = None) -> dict:
    after = _utc(created_after) if created_after else None
    before = _utc(created_before) if created_before else None
    if after and before and after >= before:
        raise ValueError("생성 기간의 시작일과 종료일을 확인하세요.")
    query = search.strip().casefold()
    rows = [row for row in _catalog(owner) if not reusable or row["kind"] != "preview"]

    def matches(row: dict) -> bool:
        if (status and row["status"] != status) or (model and model not in row["models"]):
            return False
        searchable = (row["filename"], row["model"], row["version"], row.get("label"),
                      *(source["record_id"] for source in row["sources"]))
        if query and not any(query in value.casefold() for value in searchable if value):
            return False
        if after or before:
            if not row["created_at"]:
                return False
            timestamp = _utc(datetime.fromisoformat(row["created_at"]))
            if (after and timestamp < after) or (before and timestamp >= before):
                return False
        return True

    records = [row for row in rows if matches(row)]
    return {
        "records": records[offset:offset + limit], "total": len(records),
        "active": any(row["status"] in ("queued", "running") for row in rows),
        "models": sorted({name for row in rows for name in row["models"]}),
    }


def _normalized(step: Step) -> dict:
    return operators.get("embed", step.op).parse(step.params).model_dump(mode="json")


def same_settings(req: EmbedVersion, owner: str) -> dict:
    wanted = _normalized(req.embed)
    source = req.source.model_dump()
    candidates = [
        row for row in _catalog(owner)
        if row["status"] == "done" and row["kind"] == "version" and row["source"] == source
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
        except (KeyError, ValueError):
            continue
        if same:
            matches.append(row)
    return {"records": matches, "selected": matches[0] if matches else None}


def result(owner: str, source: VersionRef, offset: int, limit: int, vector_row: int | None) -> dict:
    record = next((row for row in _catalog(owner, source.record_id)
                   if row["kind"] == source.kind and row["status"] == "done"), None)
    if record is None:
        raise KeyError(source.record_id)
    comparison = None
    if source.kind == "version":
        saved = lab_history.saved_output("embedding", owner, source.record_id, version=True)
        matrix, chunks = data_versions._version_vectors(saved, owner)
        texts = None
    elif source.kind == "preview":
        saved = lab_history.saved_output("embedding", owner, source.record_id)
        matrix = np.asarray(saved["payload"]["vectors"])
        chunks, texts = None, saved["inputs"]["texts"]
        comparison = {"similarity": saved["payload"].get("similarity"), "query": saved["inputs"].get("query"),
                      "query_similarity": saved["payload"].get("query_similarity")}
    else:
        metadata = next(row for row in _index_metadata(owner, source.record_id) if row["kind"] == source.kind)
        index = index_store.load_index(metadata["index_version"])
        matrix = index.vectors()
        indexes = _manifest_for(metadata).get("indexes") or {}
        chunks, texts = None, None

    if vector_row is not None:
        if vector_row >= len(matrix):
            raise KeyError(vector_row)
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
        elif texts is not None:
            details["text"] = texts[position]
        elif original:
            details.update({
                "index": original["index"], "chunk": original["chunk"], "text": original["search_text"],
                "model": indexes.get(original["index"], {}).get("model") or original["embed"]["model"],
            })
        return details

    rows = [row_at(position, original) for position, original in zip(positions, original_rows)]
    return {"record": record, "rows": rows, "total": len(matrix), "comparison": comparison}
