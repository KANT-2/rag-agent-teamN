"""문서 전체의 청킹 버전과 저장된 원문 범위를 조회한다."""
from __future__ import annotations

from datetime import datetime

from app import operators
from app.config import ChunkingSpec
from app.core.chunking.stream import build_stream
from app.experiments import data_versions, lab_history
from app.experiments.pdf_catalog import PdfStatus, _parser_label, _utc
from app.pipeline.work_steps import output_documents
from app.storage import db
from app.storage.artifacts import read_json, read_jsonl, read_jsonl_row


def _private_versions(owner: str) -> list[dict]:
    return db.query(f"""
        SELECT 'version' AS kind, j.job_id AS record_id, lab_runs.label AS filename,
               j.created_at, j.status, j.progress, j.error,
               json_extract(lab_runs.inputs, '$.settings.parse') AS parse,
               COALESCE(json_extract(lab_runs.inputs, '$.settings.chunking'),
                        json_extract(j.request, '$.chunking')) AS chunking,
               COALESCE(json_extract(lab_runs.inputs, '$.parents[0]'),
                        json_extract(j.request, '$.source')) AS source,
               COALESCE(json_extract(lab_runs.inputs, '$.chunk_count'),
                        json_array_length(lab_runs.payload, '$.rows')) AS chunk_count,
               NULL AS documents
          FROM data_version_jobs j
          LEFT JOIN lab_runs ON lab_runs.record_id=j.job_id AND lab_runs.owner=j.owner AND lab_runs.stage=j.stage
                            AND {lab_history.VISIBLE_PREVIEW}
         WHERE j.owner=? AND j.stage='chunking'
        UNION ALL
        SELECT 'version', record_id, label, created_at, 'done', NULL, NULL,
               json_extract(inputs, '$.settings.parse'), json_extract(inputs, '$.settings.chunking'),
               json_extract(inputs, '$.parents[0]'),
               COALESCE(json_extract(inputs, '$.chunk_count'), json_array_length(payload, '$.rows')), NULL
          FROM lab_runs
         WHERE stage='chunking' AND owner=? AND {lab_history.DOCUMENT_VERSION} AND {lab_history.VISIBLE_PREVIEW}
               AND NOT EXISTS (SELECT 1 FROM data_version_jobs j WHERE j.job_id=lab_runs.record_id)
        UNION ALL
        SELECT 'work', o.attempt_id, w.source_file, COALESCE(o.started_at, o.completed_at), 'done', NULL, NULL,
               NULL, o.config,
               CASE WHEN json_extract(o.inputs, '$.parse') IS NOT NULL
                    THEN json_object('kind', 'work', 'record_id', json_extract(o.inputs, '$.parse')) END,
               COALESCE(json_extract(o.summary, '$.chunks'), json_array_length(o.payload, '$.rows')),
               json_extract(o.summary, '$.documents')
          FROM rag_work_outputs o JOIN rag_work w USING (work_id)
         WHERE w.owner=? AND o.stage='chunking' AND o.completed_at IS NOT NULL
        """, (owner, owner, owner), ("progress", "parse", "chunking", "source", "documents"))


def _archive_metadata(record_id: str) -> dict:
    exists = db.get_conn().execute(
        "SELECT 1 FROM artifacts WHERE path=? AND category='parsed' AND work_id IS NULL", (record_id,),
    ).fetchone()
    if not exists:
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
        rows = db.query(
            f"SELECT label AS filename, json_extract(inputs, '$.settings.parse') AS parse "
            f"FROM lab_runs WHERE record_id=? AND owner=? AND stage='pdf' AND {lab_history.DOCUMENT_VERSION} "
            f"AND {lab_history.VISIBLE_PREVIEW}", (record_id, owner), ("parse",),
        )
    elif kind == "work":
        rows = db.query(
            f"SELECT w.source_file AS filename, o.config AS parse {lab_history.WORK_JOIN} "
            "WHERE o.attempt_id=? AND w.owner=? AND o.stage='parse' AND o.completed_at IS NOT NULL",
            (record_id, owner), ("parse",),
        )
    else:
        return {}
    if not rows:
        return {}
    return {**rows[0], "filename": source.get("filename") or rows[0]["filename"]}


def _archive_refs(version: str) -> list[dict]:
    return [{"stage": "pdf", "kind": "archive", "record_id": path} for path in data_versions._archive_paths(version)]


def _public_artifact(version: str, filename: str) -> str | None:
    path = f"indexes/{version}/{filename}"
    found = db.get_conn().execute("SELECT 1 FROM artifacts WHERE path=? AND work_id IS NULL", (path,)).fetchone()
    return path if found else None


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
    rows = db.query("""
        SELECT index_version AS record_id, created_at, pipeline, chunk_count
          FROM index_versions i
         WHERE i.work_id IS NULL AND i.status='ready'
           AND EXISTS (SELECT 1 FROM artifacts a WHERE a.work_id IS NULL
                         AND a.path='indexes/' || i.index_version || '/chunks.jsonl')
        """, json_cols=("pipeline",))
    for row in rows:
        version = row["record_id"]
        parents = _archive_refs(version)
        documents = _shared_documents(version, parents)
        if not documents:
            path = _public_artifact(version, "docs.jsonl") or _public_artifact(version, "chunks.jsonl")
            documents = sorted({entry["source_file"] for entry in read_jsonl(path)}) if path else []
        pipeline = row.pop("pipeline")
        row.update(kind="index", filename=", ".join(documents) or None, documents=documents,
                   status="done", progress=None, error=None, parse=pipeline.get("parse"),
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


def _method_label(name: str) -> str:
    try:
        return operators.get("chunk", name).label
    except KeyError:
        return name


def _present(row: dict) -> dict:
    parser = (row.get("parse") or {}).get("op")
    layers = (row["chunking"] or {}).get("levels", [])
    methods = [[step["op"] for step in layer["steps"]] for layer in layers]
    documents = row.get("documents") or ([row["filename"]] if row["filename"] else [])
    return {
        "kind": row["kind"], "record_id": row["record_id"], "version": row["record_id"],
        "filename": ", ".join(documents) or None, "documents": documents,
        "parse_version": row.get("parse_version", _parse_version(row["source"])),
        "parser": parser, "parser_label": _parser_label(parser) if parser else None,
        "method": " / ".join(" → ".join(_method_label(op) for op in layer) for layer in methods) or None,
        "method_names": list(dict.fromkeys(op for layer in methods for op in layer)),
        "chunk_count": row["chunk_count"], "created_at": row["created_at"], "status": row["status"],
        "progress": row["progress"], "error": row["error"], "source": _ref(row["source"]), "chunking": row["chunking"],
    }


def _catalog(owner: str) -> list[dict]:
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
    shared = _shared_versions()
    rows = sorted(private + shared, key=lambda row: (row["created_at"] or "", row["record_id"]), reverse=True)
    return [_present(row) for row in rows]


def list_versions(owner: str, *, offset: int, limit: int, search: str = "", parser: str | None = None,
                  method: str | None = None, status: PdfStatus | None = None, created_after: datetime | None = None,
                  created_before: datetime | None = None) -> dict:
    after = _utc(created_after) if created_after else None
    before = _utc(created_before) if created_before else None
    if after and before and after >= before:
        raise ValueError("생성 기간의 시작일과 종료일을 확인하세요.")
    rows = _catalog(owner)
    query = search.strip().casefold()

    def matches(row: dict) -> bool:
        if (status and row["status"] != status) or (parser and row["parser"] != parser):
            return False
        if method and method not in row["method_names"]:
            return False
        fields = ("filename", "version", "parse_version", "parser", "parser_label", "method")
        searchable = [row[key] or "" for key in fields] + row["method_names"]
        if query and not any(query in value.casefold() for value in searchable):
            return False
        if after or before:
            if not row["created_at"]:
                return False
            timestamp = _utc(datetime.fromisoformat(row["created_at"]))
            if (after and timestamp < after) or (before and timestamp >= before):
                return False
        return True

    records = [row for row in rows if matches(row)]
    parsers = sorted({row["parser"] for row in rows if row["parser"]})
    methods = sorted({method for row in rows for method in row["method_names"]})
    return {
        "records": records[offset:offset + limit], "total": len(records),
        "active": any(row["status"] in ("queued", "running") for row in rows),
        "parsers": [{"name": name, "label": _parser_label(name)} for name in parsers],
        "methods": [{"name": name, "label": _method_label(name)} for name in methods],
    }


def same_settings(req: data_versions.ChunkVersion, owner: str) -> dict:
    wanted = data_versions.chunk_config(req.chunking).chunking
    source = req.source.model_dump()
    if source["kind"] == "work" and "filename" not in source:
        primary = _source_metadata(source, owner).get("filename")
        if primary:
            source["filename"] = primary
    for row in _catalog(owner):
        if row["status"] != "done" or not row["chunking"]:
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
        skip = settings["chunking"].get("skip_front_matter", True)
        text = build_stream(document, pages, skip_front_matter=skip).text
    except (FileNotFoundError, KeyError, TypeError, ValueError):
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
        raise KeyError("청킹 버전을 찾을 수 없습니다.")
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
        raise KeyError("청킹 버전에서 문서를 찾을 수 없습니다.")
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
        output = output_documents(payload)
        documents = [doc["source_file"] for doc in output]
        selected = filename or documents[0]
        if selected not in documents:
            raise KeyError("청킹 버전에서 문서를 찾을 수 없습니다.")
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
        raise KeyError("청킹 버전을 찾을 수 없습니다.")
    if filename is not None and filename != selected:
        raise KeyError("청킹 버전에서 문서를 찾을 수 없습니다.")
    return _result(owner, selected, [selected], settings, parents, stream, payload["rows"], offset, limit, include_text)
