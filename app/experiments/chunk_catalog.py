"""문서 전체의 청킹 버전과 저장된 원문 범위를 조회한다."""
from __future__ import annotations

from app.pipeline.document_stream import document_stream

from sqlalchemy import exists, func, select
from app.storage.models import Artifact, IndexVersionRecord, LabRun, RagWork, WorkOutput
from app.experiments import version_aliases
from app.experiments.catalog import version_jobs

from datetime import datetime

from app.config import ChunkingSpec
from sqlalchemy.exc import NoResultFound
from app.experiments import data_versions, lab_history
from app.experiments.catalog import newest_first, operator_label, page
from app.storage import db
from app.storage.artifacts import read_json, read_jsonl, read_jsonl_row
from app.storage.status import IndexStatus, JobStatus


def _private_versions(owner: str) -> list[dict]:
    records = []
    for job in version_jobs("chunking", owner):
        inputs = job["inputs"] or {}
        settings = inputs.get("settings") or {}
        parents = inputs.get("parents") or []
        records.append({"kind": "version", "record_id": job["job_id"], "filename": job["label"],
            "created_at": job["created_at"], "created_by": job["created_by"],
            "status": job["status"], "progress": job["progress"], "error": job["error"],
            "parse": settings.get("parse"), "chunking": settings.get("chunking", job["payload"]["chunking"]),
            "source": parents[0] if parents else job["payload"]["source"], "chunk_count": inputs.get("chunk_count"),
            "documents": None})
    outputs = db.rows(select(WorkOutput.attempt_id, RagWork.source_file, RagWork.owner.label("created_by"), WorkOutput.started_at, WorkOutput.config,
        WorkOutput.inputs, WorkOutput.summary, func.coalesce(WorkOutput.summary['chunks'].as_integer(), func.json_array_length(WorkOutput.payload, "$.rows")).label("row_count"))
        .join(RagWork, RagWork.work_id == WorkOutput.work_id).where(WorkOutput.stage == "chunking"))
    for output in outputs:
        parse = output["inputs"].get("parse")
        records.append({"kind": "work", "record_id": output["attempt_id"], "filename": output["source_file"],
            "created_at": output["started_at"], "created_by": output["created_by"],
            "status": JobStatus.DONE, "progress": None, "error": None,
            "parse": None, "chunking": output["config"],
            "source": {"kind": "work", "record_id": parse} if parse else None,
            "chunk_count": output["summary"].get("chunks", output["row_count"]),
            "documents": output["summary"].get("documents")})
    return records


def _archive_metadata(record_id: str) -> dict:
    if db.scalar(select(Artifact.path).where(Artifact.path == record_id, Artifact.category == "parsed",
                                           Artifact.work_id.is_(None))) is None:
        return {}
    index = data_versions.archive_pdf_index(record_id)
    try:
        first = read_jsonl_row(record_id, 0) or {}
    except FileNotFoundError:
        first = {}
    return {"filename": first.get("source_file"), "parse": index.get("pipeline", {}).get("parse")}


def _source_metadata(source: dict, owner: str) -> dict:
    kind, record_id = source["kind"], source["record_id"]
    if kind == "archive":
        return _archive_metadata(record_id)
    if kind == "version":
        record = db.row(select(LabRun.label.label("filename"), LabRun.inputs["settings"]["parse"].label("parse"))
            .where(LabRun.record_id == record_id, LabRun.stage == "pdf", lab_history.DOCUMENT_VERSION))
    elif kind == "work":
        record = db.row(select(RagWork.source_file.label("filename"), WorkOutput.config.label("parse"))
            .join(RagWork, RagWork.work_id == WorkOutput.work_id)
            .where(WorkOutput.attempt_id == record_id, WorkOutput.stage == "parse"))
    else:
        return {}
    return {**record, "filename": source.get("filename") or record["filename"]} if record else {}


def _archive_refs(version: str) -> list[dict]:
    return [{"stage": "pdf", "kind": "archive", "record_id": path} for path in data_versions._archive_paths(version)]


def _public_artifact(version: str, filename: str) -> str | None:
    return db.scalar(select(Artifact.path).where(Artifact.path == f"indexes/{version}/{filename}", Artifact.work_id.is_(None)))


def _manifest_documents(version: str) -> list[str]:
    manifest = _public_artifact(version, "manifest.json")
    if manifest:
        try:
            documents = read_json(manifest).get("documents")
        except FileNotFoundError:
            return []
        if isinstance(documents, list):
            return [name for name in documents if isinstance(name, str)]
    return []


def _shared_documents(version: str, parents: list[dict]) -> list[str]:
    names = set(_manifest_documents(version))
    if len(parents) > len(names):
        names.update(name for ref in parents if (name := _archive_metadata(ref["record_id"]).get("filename")))
    return sorted(names)


def _shared_versions() -> list[dict]:
    rows = db.rows(select(IndexVersionRecord.index_version.label("record_id"), IndexVersionRecord.created_at,
        IndexVersionRecord.created_by, IndexVersionRecord.pipeline, IndexVersionRecord.chunk_count).where(IndexVersionRecord.work_id.is_(None),
        IndexVersionRecord.status == IndexStatus.READY, exists(select(Artifact.path).where(Artifact.work_id.is_(None),
            Artifact.path == "indexes/" + IndexVersionRecord.index_version + "/chunks.jsonl"))))
    for row in rows:
        version = row["record_id"]
        parents = _archive_refs(version)
        documents = _shared_documents(version, parents)
        if not documents:
            path = _public_artifact(version, "docs.jsonl") or _public_artifact(version, "chunks.jsonl")
            documents = sorted({entry["source_file"] for entry in read_jsonl(path)}) if path else []
        pipeline = row.pop("pipeline")
        row.update(kind="index", filename=", ".join(documents) or None, documents=documents,
                   status=JobStatus.DONE, progress=None, error=None, parse=pipeline.get("parse"),
                   chunking=pipeline.get("chunking"), source=parents[0] if len(parents) == len(documents) == 1 else None,
                   parse_version=version if parents else None)
    return rows


def _ref(source: dict | None) -> dict | None:
    return data_versions.VersionRef.model_validate(source).model_dump() if source else None


def _parse_version(source: dict | None) -> str | None:
    if source is None:
        return None
    if source["kind"] == "archive":
        return source["record_id"].removesuffix(".jsonl").rsplit("__", 1)[-1]
    return source["record_id"]


def _present(row: dict) -> dict:
    parser = (row.get("parse") or {}).get("op")
    layers = (row["chunking"] or {}).get("levels", [])
    methods = [[step["op"] for step in layer["steps"]] for layer in layers]
    documents = row.get("documents") or ([row["filename"]] if row["filename"] else [])
    return {
        "kind": row["kind"], "record_id": row["record_id"], "version": row["record_id"],
        "filename": ", ".join(documents) or None, "documents": documents,
        "parse_version": row.get("parse_version", _parse_version(row["source"])),
        "parser": parser, "parser_label": operator_label("parse", parser) if parser else None,
        "method": " / ".join(" → ".join(operator_label("chunk", op) for op in layer) for layer in methods) or None,
        "method_names": list(dict.fromkeys(op for layer in methods for op in layer)),
        "chunk_count": row["chunk_count"], "created_at": row["created_at"], "created_by": row["created_by"], "status": row["status"],
        "progress": row["progress"], "error": row["error"], "source": _ref(row["source"]), "chunking": row["chunking"],
    }


def catalog_records(owner: str) -> list[dict]:
    metadata = {}
    private = _private_versions(owner)
    for row in private:
        source = row["source"]
        if source is None or (row["filename"] and row["parse"]):
            continue
        key = (source["kind"], source["record_id"], source.get("filename"))
        if key not in metadata:
            metadata[key] = _source_metadata(source, owner)
        row["filename"] = row["filename"] or metadata[key].get("filename")
        row["parse"] = row["parse"] or metadata[key].get("parse")
    return version_aliases.attach([_present(row) for row in newest_first(private + _shared_versions())], owner, "chunking")


def list_versions(owner: str, *, offset: int, limit: int, search: str = "", grouped: bool = False, parser: str | None = None,
                  method: str | None = None, status: JobStatus | None = None, created_after: datetime | None = None,
                  created_before: datetime | None = None) -> dict:
    rows = catalog_records(owner)
    fields = ("filename", "version", "parse_version", "parser", "parser_label", "method")
    result = page(rows, group_stage="chunking" if grouped else None, offset=offset, limit=limit, search=search, status=status, created_after=created_after,
                  created_before=created_before,
                  searchable=lambda row: [*(row[key] for key in fields), *row["method_names"]],
                  keep=lambda row: (not parser or row["parser"] == parser)
                  and (not method or method in row["method_names"]))
    parsers = sorted({row["parser"] for row in rows if row["parser"]})
    methods = sorted({method for row in rows for method in row["method_names"]})
    return {
        **result,
        "parsers": [{"name": name, "label": operator_label("parse", name)} for name in parsers],
        "methods": [{"name": name, "label": operator_label("chunk", name)} for name in methods],
    }


def same_settings(req: data_versions.ChunkVersion, owner: str) -> dict:
    wanted = data_versions.chunk_config(req.chunking).chunking
    source = req.source.model_dump()
    if source["kind"] == "work" and "filename" not in source:
        primary = _source_metadata(source, owner).get("filename")
        if primary:
            source["filename"] = primary
    for row in catalog_records(owner):
        if row["status"] != JobStatus.DONE or not row["chunking"]:
            continue
        saved_source = row["source"]
        if saved_source and saved_source["kind"] == "work" and len(row["documents"]) == 1:
            saved_source = {"filename": row["documents"][0], **saved_source}
        if saved_source != source:
            continue
        try:
            saved = data_versions.chunk_config(ChunkingSpec.model_validate(row["chunking"])).chunking
        except ValueError:
            continue
        if saved == wanted:
            return {"selected": row}
    return {"selected": None}


def _historical_text(owner: str, parents: list[dict], settings: dict, rows: list[dict]) -> str | None:
    if len(parents) != 1 or not settings.get("chunking"):
        return None
    try:
        source = data_versions.VersionRef.model_validate(parents[0])
        document, pages, _ = data_versions._parsed(source, owner)
        spec = ChunkingSpec.model_validate(settings["chunking"])
        text = document_stream(document, pages, spec).text
    except (NoResultFound, FileNotFoundError, KeyError, TypeError, ValueError):
        return None
    if any(text[row["char_start"]:row["char_end"]].strip() != row["text"] for row in rows):
        return None
    return text


def _result(owner: str, filename: str | None, documents: list[str], settings: dict, parents: list[dict],
            text: str | None, rows: list[dict], offset: int, limit: int, include_text: bool) -> dict:
    if include_text and text is None:
        text = _historical_text(owner, parents, settings, rows)
    return {"filename": filename, "documents": documents, "settings": settings, "parents": parents,
            "source_text": text if include_text else None, "rows": rows[offset:offset + limit], "total": len(rows)}


def _shared_result(record_id: str, owner: str, filename: str | None, offset: int,
                   limit: int, include_text: bool) -> dict:
    index = data_versions._public_index(record_id)
    chunks_path = _public_artifact(record_id, "chunks.jsonl")
    if not chunks_path:
        raise NoResultFound("청킹 버전을 찾을 수 없습니다.")
    rows = read_jsonl(chunks_path)
    parents = _archive_refs(record_id)
    docs_path = _public_artifact(record_id, "docs.jsonl")
    names = {row["source_file"] for row in rows}
    names.update(_shared_documents(record_id, parents))
    stored_docs = []
    if docs_path and (include_text or not names or (filename is not None and filename not in names)):
        stored_docs = read_jsonl(docs_path)
        names.update(doc["source_file"] for doc in stored_docs)
    documents = sorted(names)
    if filename is not None and filename not in names:
        raise NoResultFound("청킹 버전에서 문서를 찾을 수 없습니다.")
    selected = filename or next(iter(documents), None)
    stream = next((row["text"] for row in stored_docs if row["source_file"] == selected), None)
    filtered = [row for row in rows if row["source_file"] == selected]
    settings = {key: index["pipeline"].get(key) for key in ("parse", "chunking")}
    fallback_parents = parents
    if len(documents) > 1 and include_text and stream is None:
        fallback_parents = [ref for ref in parents if _archive_metadata(ref["record_id"]).get("filename") == selected]
    result = _result(owner, selected, documents, settings, fallback_parents, stream, filtered, offset, limit, include_text)
    return {**result, "parents": parents}


def detail(owner: str, source: data_versions.VersionRef, filename: str | None, offset: int, limit: int,
           include_text: bool) -> dict:
    record_id = source.record_id
    if source.kind == "index":
        return _shared_result(record_id, owner, filename, offset, limit, include_text)
    if source.kind == "version":
        record = lab_history.saved_output("chunking", owner, record_id, version=True)
        settings = record["inputs"]["settings"]
        parents = record["inputs"].get("parents", [])
        payload = record["payload"]
        selected = payload.get("source_file") or record["label"]
        stream = payload.get("source_text")
    elif source.kind == "work":
        record = lab_history.work_output("chunking", owner, record_id)
        payload = record["payload"]
        output = payload["documents"]
        documents = [doc["source_file"] for doc in output]
        selected = filename or documents[0]
        if selected not in documents:
            raise NoResultFound("청킹 버전에서 문서를 찾을 수 없습니다.")
        parent_id = (record["inputs"] or {}).get("parse")
        parents = [{"stage": "pdf", "kind": "work", "record_id": parent_id}] if parent_id else []
        if parents and len(documents) > 1:
            parents[0]["filename"] = selected
        parse = _source_metadata(parents[0], owner).get("parse") if parents else None
        settings = {"parse": parse, "chunking": record["config"]}
        stream = next(doc.get("text") for doc in output if doc["source_file"] == selected)
        rows = [row for row in payload["rows"] if row["source_file"] == selected]
        return _result(owner, selected, documents, settings, parents, stream, rows, offset, limit, include_text)
    else:
        raise NoResultFound("청킹 버전을 찾을 수 없습니다.")
    if filename is not None and filename != selected:
        raise NoResultFound("청킹 버전에서 문서를 찾을 수 없습니다.")
    return _result(owner, selected, [selected], settings, parents, stream, payload["rows"], offset, limit, include_text)
