"""검색 실행 목록, 동일 요청 확인, 저장된 결과와 입력 버전."""
from __future__ import annotations

from sqlalchemy import case, exists, func, select
from sqlalchemy.orm import aliased
from app.storage.models import Artifact, Job, LabRun, RagWork, Run, WorkOutput
from app.experiments import version_aliases
from app.experiments.catalog import newest_first, version_jobs

from datetime import datetime
from pathlib import Path

from app.experiments import data_versions, lab_history
from app.experiments.catalog import page
from app.storage import db
from app.storage.status import JobStatus
SEARCH_METHODS = {"bm25": "BM25", "dense": "벡터 검색", "hybrid": "하이브리드", "fusion": "퓨전", "rerank": "재정렬"}


def _rows(owner: str) -> list[dict]:
    records = []
    for job in version_jobs("retrieval", owner):
        inputs = job["inputs"] if job["inputs"] is not None else job["payload"]
        records.append({"kind": "preview", "record_id": job["job_id"], "question": job["payload"]["question"],
            "created_at": job["created_at"], "created_by": job["created_by"],
            "status": job["status"], "progress": job["progress"], "error": job["error"],
            "inputs": inputs, "hit_count": (job["inputs"] or {}).get("hit_count"), "step": None})
    for saved in db.rows(select(LabRun.record_id, LabRun.label, LabRun.created_at, LabRun.owner.label("created_by"), LabRun.inputs).where(
        LabRun.stage == "retrieval", ~exists(select(Job.job_id).where(Job.job_id == LabRun.record_id)))):
        records.append({"kind": "preview", "record_id": saved["record_id"], "question": saved["label"],
            "created_at": saved["created_at"], "created_by": saved["created_by"],
            "status": JobStatus.DONE, "progress": None, "error": None,
            "inputs": saved["inputs"], "hit_count": saved["inputs"].get("hit_count"), "step": None})
    for output in db.rows(select(WorkOutput.attempt_id, lab_history.WORK_QUESTION.label("question"), WorkOutput.started_at,
        RagWork.owner.label("created_by"),
        WorkOutput.inputs, WorkOutput.stage, WorkOutput.trace_id, func.json_array_length(WorkOutput.payload, "$.rows").label("hit_count"))
        .join(RagWork, RagWork.work_id == WorkOutput.work_id).where(
            WorkOutput.stage.in_(("dense", "bm25", "fusion", "rerank")))):
        records.append({"kind": "work", "record_id": output["attempt_id"], "question": output["question"],
            "created_at": output["started_at"], "created_by": output["created_by"],
            "status": JobStatus.DONE, "progress": None, "error": None,
            "run_group": output["trace_id"] or output["attempt_id"], "inputs": output["inputs"], "hit_count": output["hit_count"], "step": output["stage"]})
    for run in db.rows(select(Run.run_id, Run.question, Run.created_at, Run.created_by, Run.index_version,
        Run.summary["n_results"].as_integer().label("hit_count")).where(lab_history.ARCHIVED_SEARCH)):
        records.append({"kind": "archive", "record_id": run["run_id"], "question": run["question"],
            "created_at": run["created_at"], "created_by": run["created_by"],
            "status": JobStatus.DONE, "progress": None, "error": None,
            "inputs": {"index_version": run["index_version"]}, "hit_count": run["hit_count"], "step": None})
    return newest_first(records)


def _work_source(inputs: dict, step: str) -> dict | None:
    parent = {"bm25": ("chunking", "chunking"), "dense": ("embedding", "embed")}.get(step)
    if parent and inputs.get(parent[1]):
        return {"stage": parent[0], "kind": "work", "record_id": inputs[parent[1]]}
    return None


def _present(row: dict) -> dict:
    inputs = row["inputs"] or {}
    settings = inputs.get("settings") or {}
    source = next(iter(inputs.get("parents") or []), None)
    method = settings.get("method") or (inputs.get("quick") or {}).get("method")
    if row["step"]:
        method = row["step"]
        source = _work_source(inputs, row["step"])
    elif not source and inputs.get("stage") in ("chunking", "embedding") and inputs.get("source"):
        source = {"stage": inputs["stage"], **inputs["source"]}
    if source and not method:
        method = "bm25" if source["stage"] == "chunking" else "dense"
    if not source and inputs.get("index_version"):
        source = {"stage": "index", "kind": "index", "record_id": inputs["index_version"]}
    request = {key: inputs.get(key) for key in ("top_k", "level", "index")} if inputs.get("source") else None
    return {
        "kind": row["kind"], "record_id": row["record_id"], "version": row["record_id"],
        "run_group":row.get("run_group"), "question": row["question"], "source": source, "method": method,
        "method_label": SEARCH_METHODS.get(method, method),
        "created_at": row["created_at"], "created_by": row["created_by"], "status": row["status"], "hit_count": row["hit_count"],
        "progress": row["progress"], "error": row["error"], "request": request,
    }


def catalog_records(owner: str) -> list[dict]:
    return version_aliases.attach([_present(row) for row in _rows(owner)], owner, "search")


def list_searches(owner: str, *, offset: int, limit: int, search: str = "", grouped: bool = False, method: str | None = None,
                  status: JobStatus | None = None, source_stage: str | None = None,
                  created_after: datetime | None = None, created_before: datetime | None = None) -> dict:
    rows = catalog_records(owner)
    result = page(rows, group_stage="search" if grouped else None, offset=offset, limit=limit, search=search, status=status, created_after=created_after,
                  created_before=created_before,
                  searchable=lambda row: (row["question"], (row["source"] or {}).get("record_id"), row["version"],
                                          row["method_label"]),
                  keep=lambda row: (not method or row["method"] == method)
                  and (not source_stage or (row["source"] or {}).get("stage") == source_stage))
    methods = sorted({row["method"] for row in rows if row["method"]})
    return {**result, "methods": [{"name": name, "label": SEARCH_METHODS.get(name, name)} for name in methods]}


def same_search(req: data_versions.VersionSearch, owner: str) -> dict:
    question = req.question.strip()
    if not question:
        raise ValueError("질문을 입력하세요.")
    for row in _rows(owner):
        if row["kind"] != "preview" or row["status"] != JobStatus.DONE:
            continue
        inputs = row["inputs"] or {}
        if (inputs.get("question"), inputs.get("stage"), inputs.get("source"), inputs.get("top_k"),
                inputs.get("level"), inputs.get("index")) == (
                question, req.stage, req.source.model_dump(), req.top_k, req.level, req.index):
            return {"selected": version_aliases.attach([_present(row)], owner, "search")[0]}
    return {"selected": None}


def _version_metadata(owner: str, stage: str, record_id: str) -> dict:
    return db.row(select(LabRun.label, LabRun.inputs["parents"].label("parents")).where(
        LabRun.stage == stage, LabRun.record_id == record_id, lab_history.DOCUMENT_VERSION)) or {}


def _work_pdf(owner: str, record_id: str) -> dict | None:
    parsed, parsed_work = aliased(WorkOutput), aliased(RagWork)
    parse_id = case((WorkOutput.stage == "parse", WorkOutput.attempt_id), else_=WorkOutput.inputs["parse"].as_string())
    return db.row(select(parsed_work.source_file, parsed.attempt_id, parsed.summary["documents"].label("documents"))
        .select_from(WorkOutput).join(RagWork, RagWork.work_id == WorkOutput.work_id)
        .join(parsed, (parsed.stage == "parse") & (parsed.attempt_id == parse_id))
        .join(parsed_work, parsed_work.work_id == parsed.work_id)
        .where(WorkOutput.attempt_id == record_id))


def _archive_sources(paths: list[str], hits: list[dict]) -> dict:
    # Shared parses use the document ID stored in each search hit as their artifact key.
    paths_by_document = {Path(path).stem.rsplit("__", 1)[0]: path for path in paths}
    return {hit["source_file"]: {"kind": "archive", "record_id": path}
            for hit in hits if hit.get("source_file") and (path := paths_by_document.get(hit.get("document_id")))}


def _pdf_sources(owner: str, source: dict | None, hits: list[dict]) -> dict:
    filenames = {hit["source_file"] for hit in hits if hit.get("source_file")}
    if not source or not filenames:
        return {}
    if source.get("stage") == "embedding" and source["kind"] == "version":
        meta = _version_metadata(owner, "embedding", source["record_id"])
        source = next((parent for parent in meta.get("parents") or [] if parent.get("stage") == "chunking"), None)
        if not source:
            return {}
    kind, record_id = source["kind"], source["record_id"]
    if kind == "index":
        return _archive_sources(data_versions._archive_paths(record_id), hits)
    if kind == "work":
        work = _work_pdf(owner, record_id)
        if not work:
            return {}
        documents = work["documents"] or [work["source_file"]]
        return {name: {"kind": "work", "record_id": work["attempt_id"]}
                for name in documents if name in filenames and name == source.get("filename", name)}
    if kind == "version" and source.get("stage") == "chunking":
        meta = _version_metadata(owner, "chunking", record_id)
        parent = next((item for item in meta.get("parents") or [] if item.get("stage") == "pdf"), None)
        return _pdf_sources(owner, parent, hits)
    if kind == "version" and source.get("stage") == "pdf":
        name = _version_metadata(owner, "pdf", record_id).get("label")
        return {name: {"kind": "version", "record_id": record_id}} if name in filenames else {}
    if kind == "archive" and source.get("stage") == "pdf":
        row = db.row(select(Artifact.path).where(Artifact.path == record_id, lab_history.ARCHIVED_PDF))
        return _archive_sources([row["path"]], hits) if row else {}
    return {}


def result(owner: str, ref: data_versions.VersionRef) -> dict:
    response = lab_history.read_run("retrieval", owner, ref.kind, ref.record_id, None, 0, 500)
    content = response["result"]
    parent = next(iter(response.get("parents") or []), None)
    if ref.kind == "work":
        origin = {"stage": "retrieval", "kind": "work", "record_id": ref.record_id}
        pdf_sources = _pdf_sources(owner, origin, content["rows"]) or _pdf_sources(owner, parent, content["rows"])
        return {
            "search": {"question": response["question"], "retrieval": content["rows"],
                       "trace_id": content.get("trace_id"), "index_version": content.get("index_version")},
            "source": parent, "settings": {"method": response["step"], "config": content["config"]},
            "pdf_sources": pdf_sources,
        }
    source = content.get("source") or parent
    if source is None and content.get("index_version"):
        source = {"stage": "index", "kind": "index", "record_id": content["index_version"]}
    settings = response.get("settings") or {}
    if not settings:
        config = content.get("config") or {}
        quick = (response.get("inputs") or {}).get("quick") or {}
        settings = {**quick, **{key: config[key] for key in ("query", "query_embedding", "retrieval", "post") if key in config}}
    return {"search": content, "source": source, "settings": settings,
            "pdf_sources": _pdf_sources(owner, source, content.get("retrieval") or [])}
