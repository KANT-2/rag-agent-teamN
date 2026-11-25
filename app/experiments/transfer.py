"""로컬 Lab 실행을 데이터 묶음으로 옮긴다. 인증 정보와 실행 대기열은 이관하지 않는다."""
from __future__ import annotations

import base64
import hashlib
import json
import io
from pathlib import Path
import numpy as np

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.config import get_settings, git_commit_sha
from app.evaluation.dataset import eval_dir
from app.schemas.models import utcnow
from app.storage import db, models
from app.storage.artifacts import _key, read_json, write_json

SCHEMA = "rag-lab-result-v1"
MODELS = {model.__tablename__: model for model in (models.RagWork, models.WorkOutput, models.WorkTrace,
    models.IndexVersionRecord, models.Artifact, models.StageTrace, models.LabRun, models.Job,
    models.Experiment, models.ExperimentNote, models.NoteRevision, models.EvalResult, models.Run, models.InputBlob)}
PRIVATE_KEYS = {"credential", "api_key", "openai_api_key", "access_token", "refresh_token", "client_secret", "session_secret", "authorization"}
TEXT_FIELDS = {"text", "raw_text", "content", "content_markdown", "answer", "question", "prompt", "hypothesis", "purpose"}


class Bundle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str
    exported_at: str
    source_code_sha: str | None = None
    roots: dict[str, list[str]]
    tables: dict[str, list[dict]]
    datasets: dict[str, str] = Field(default_factory=dict)
    pdfs: dict[str, str] = Field(default_factory=dict)


def export(*, work_id: str | None = None, experiment_id: str | None = None) -> dict:
    """선택한 작업/실험과 재현에 필요한 앞 단계·벡터·Trace만 모은다."""
    if bool(work_id) == bool(experiment_id):
        raise ValueError("작업 ID 또는 실험 ID 하나를 선택하세요.")
    tables, pending, seen = {}, [], set()
    datasets, pdfs = {}, {}
    aliases = {"work": models.RagWork, "output": models.WorkOutput, "index": models.IndexVersionRecord,
               "version": models.LabRun, "experiment": models.Experiment, "run": models.Run, "artifact": models.Artifact,
               "input": models.InputBlob, "job": models.Job}

    def enqueue(kind, value):
        if isinstance(value, str) and value:
            pending.append((kind, value))

    def references(value, field=""):
        if isinstance(value, dict):
            if "kind" in value and "record_id" in value:
                kind = {"work": "output", "version": "version", "preview": "version", "archive": "artifact", "index": "index"}.get(value["kind"])
                if kind:
                    enqueue(kind, value["record_id"])
            if "content_ref" in value:
                enqueue("input", value["content_ref"]["sha256"])
            for key, item in value.items():
                references(item, key)
        elif isinstance(value, list):
            for item in value:
                references(item, field)
        elif isinstance(value, str) and field not in TEXT_FIELDS:
            if value.endswith(".pdf") and Path(value).name == value:
                path = get_settings().pdf_dir / value
                if path.is_file() and value not in pdfs:
                    pdfs[value] = hashlib.sha256(path.read_bytes()).hexdigest()
            kind = {"work_id": "work", "attempt_id": "output", "index_version": "index", "experiment_id": "experiment",
                    "parent_experiment_id": "experiment", "peer": "experiment", "run_id": "run", "trace_id": "trace",
                    "job_id": "job", "record_id": "version"}.get(field)
            if kind:
                enqueue(kind, value)
            elif value.startswith("step_"):
                enqueue("output", value)
            elif value.startswith(("parsed/", "indexes/", "traces/", "runs/", "experiments/")):
                enqueue("artifact", value)

    def add(model, row):
        if row is None:
            return
        key = (model.__tablename__, tuple(row[column.name] for column in model.__table__.primary_key))
        if key in seen:
            return
        seen.add(key)
        row = {key: value for key, value in row.items() if key != "credential"}
        references(row)
        if model is models.Artifact:
            payload = row["payload"]
            if row["format"] == "json":
                references(json.loads(payload))
            elif row["format"] == "jsonl":
                for line in payload.splitlines():
                    if line.strip():
                        references(json.loads(line))
            row = {**row, "payload": base64.b64encode(payload).decode()}
        tables.setdefault(model.__tablename__, []).append(row)

    enqueue("work" if work_id else "experiment", work_id or experiment_id)
    with db.session():
        while pending:
            kind, value = pending.pop()
            if kind == "trace":
                for row in db.rows(select(models.StageTrace).where(models.StageTrace.trace_id == value)):
                    add(models.StageTrace, row)
                continue
            model = aliases[kind]
            pk = next(iter(model.__table__.primary_key))
            row = db.row(select(model).where(pk == value))
            if row is None or (model.__tablename__, (value,)) in seen:
                continue
            add(model, row)
            if model is models.RagWork:
                for output in db.rows(select(models.WorkOutput).where(models.WorkOutput.work_id == value)):
                    add(models.WorkOutput, output)
                for trace in db.rows(select(models.WorkTrace).where(models.WorkTrace.work_id == value)):
                    add(models.WorkTrace, trace)
                for filename in row["state"]["source_files"]:
                    if Path(filename).name != filename:
                        raise ValueError("잘못된 원본 PDF 이름입니다.")
                    path = get_settings().pdf_dir / filename
                    if path.is_file():
                        pdfs[filename] = hashlib.sha256(path.read_bytes()).hexdigest()
            elif model is models.IndexVersionRecord:
                for artifact in db.rows(select(models.Artifact).where(
                    models.Artifact.path.startswith(f"indexes/{value}/") | models.Artifact.path.endswith(f"__{value}.jsonl"))):
                    add(models.Artifact, artifact)
            elif model is models.LabRun:
                enqueue("job", value)
            elif model is models.Experiment:
                for run in db.rows(select(models.Run).where(models.Run.experiment_id == value)):
                    add(models.Run, run)
                for result in db.rows(select(models.EvalResult).where(models.EvalResult.experiment_id == value)):
                    add(models.EvalResult, result)
                note = db.row(select(models.ExperimentNote).where(models.ExperimentNote.experiment_id == value))
                if note:
                    add(models.ExperimentNote, note)
                    for revision in db.rows(select(models.NoteRevision).where(models.NoteRevision.note_id == note["note_id"])):
                        add(models.NoteRevision, revision)
                if not (row.get("notes") or {}).get("questions"):
                    if Path(row["dataset_name"]).name != row["dataset_name"]:
                        raise ValueError("잘못된 평가셋 이름입니다.")
                    path = eval_dir() / (row["dataset_name"] + ".jsonl")
                    if path.is_file():
                        datasets[path.name] = base64.b64encode(path.read_bytes()).decode()
    if not tables.get(models.RagWork.__tablename__ if work_id else models.Experiment.__tablename__):
        raise ValueError("내보낼 작업·실험을 찾을 수 없습니다.")
    return Bundle(schema_version=SCHEMA, exported_at=utcnow().isoformat(), source_code_sha=git_commit_sha(),
                  roots={"works": [work_id] if work_id else [], "experiments": [experiment_id] if experiment_id else []},
                  tables=tables, datasets=datasets, pdfs=pdfs).model_dump()


def register(bundle: Bundle, account: str) -> dict:
    if bundle.schema_version != SCHEMA:
        raise ValueError("지원하지 않는 Lab 결과 파일입니다.")
    if set(bundle.tables) - set(MODELS) or sum(map(len, bundle.tables.values())) > 50000:
        raise ValueError("등록할 수 없는 테이블이나 너무 많은 기록이 포함돼 있습니다.")
    if set(bundle.roots) - {"works", "experiments"} or not any(bundle.roots.values()):
        raise ValueError("등록할 작업·실험 ID가 없습니다.")
    for kind, table, column in (("works", "rag_work", "work_id"), ("experiments", "experiments", "experiment_id")):
        present = {row.get(column) for row in bundle.tables.get(table, [])}
        if not set(bundle.roots.get(kind, [])) <= present:
            raise ValueError("등록할 작업·실험의 원본 기록이 없습니다.")
    digest = hashlib.sha256(json.dumps(bundle.model_dump(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    namespace = hashlib.sha256((account + digest).encode()).hexdigest()[:16]
    receipt_path = f"experiments/local-imports/{namespace}.json"
    ids, paths = {}, {}
    for table, rows in bundle.tables.items():
        model = MODELS[table]
        columns = {column.name for column in model.__table__.columns}
        for row in rows:
            if set(row) - columns or "credential" in row:
                raise ValueError("인증 정보 또는 알 수 없는 필드가 포함돼 있습니다.")
            if any(column.name not in row for column in model.__table__.primary_key):
                raise ValueError("기록 식별자가 빠져 있습니다.")
            if model not in (models.InputBlob, models.Artifact):
                for column in model.__table__.primary_key:
                    old = row[column.name]
                    if isinstance(old, str):
                        ids[old] = f"import_{namespace}_{old}"
            if model is models.StageTrace and row.get("trace_id"):
                ids[row["trace_id"]] = f"import_{namespace}_{row['trace_id']}"
    for row in bundle.tables.get("artifacts", []):
        old = _key(row["path"])
        new = old
        for before, after in sorted(ids.items(), key=lambda pair: -len(pair[0])):
            new = new.replace(before, after)
        if new == old:
            new = f"{old.split('/', 1)[0]}/import_{namespace}/{old.split('/', 1)[1]}"
        paths[old] = _key(new)

    def rewrite(value, field=""):
        if isinstance(value, dict):
            if set(key.casefold() for key in value) & PRIVATE_KEYS:
                raise ValueError("인증 정보가 포함된 파일은 등록할 수 없습니다.")
            return {key: rewrite(item, key) for key, item in value.items()}
        if isinstance(value, list):
            return [rewrite(item, field) for item in value]
        return paths.get(value, ids.get(value, value)) if isinstance(value, str) and field not in TEXT_FIELDS else value

    for filename, expected in bundle.pdfs.items():
        if Path(filename).name != filename:
            raise ValueError("잘못된 PDF 이름입니다.")
        path = get_settings().pdf_dir / filename
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"공용 Lab에 동일한 원본 PDF가 필요합니다: {filename}")
    created_files = []
    try:
        with db.transaction():
            if db.scalar(select(models.Artifact.path).where(models.Artifact.path == receipt_path)):
                return read_json(receipt_path)
            dataset_names = {}
            for filename, encoded in bundle.datasets.items():
                if Path(filename).name != filename or not filename.endswith(".jsonl"):
                    raise ValueError("잘못된 평가셋 이름입니다.")
                data = base64.b64decode(encoded, validate=True)
                # 원본 바이트를 그대로 보존해 기존 dataset_version 해시와 일치시킨다.
                for line in data.splitlines():
                    if line.strip() and not line.lstrip().startswith(b'//'):
                        json.loads(line)
                path = eval_dir() / filename
                if path.exists() and path.read_bytes() != data:
                    path = path.with_name(f"import_{namespace}_{filename}")
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                    created_files.append(path)
                dataset_names[filename.removesuffix(".jsonl")] = path.stem
            for table, rows in bundle.tables.items():
                model = MODELS[table]
                for original in rows:
                    row = rewrite(original)
                    if model is models.Artifact:
                        data = base64.b64decode(original["payload"], validate=True)
                        if row["category"] != row["path"].split("/", 1)[0] or row["format"] not in {"json", "jsonl", "npy"}:
                            raise ValueError("산출물 분류·형식이 올바르지 않습니다.")
                        if row["format"] == "json":
                            data = json.dumps(rewrite(json.loads(data)), ensure_ascii=False).encode()
                        elif row["format"] == "jsonl":
                            data = b''.join(json.dumps(rewrite(json.loads(line)), ensure_ascii=False).encode() + b'\n'
                                            for line in data.splitlines() if line.strip())
                        else:
                            stream = io.BytesIO(data)
                            version = np.lib.format.read_magic(stream)
                            if version not in {(1, 0), (2, 0)}:
                                raise ValueError("지원하지 않는 벡터 파일 형식입니다.")
                            header = np.lib.format.read_array_header_1_0 if version == (1, 0) else np.lib.format.read_array_header_2_0
                            shape, _, dtype = header(stream)
                            size = dtype.itemsize
                            for dimension in shape:
                                if dimension < 0:
                                    raise ValueError("벡터 크기가 올바르지 않습니다.")
                                size *= dimension
                            if dtype.hasobject or dtype.kind not in "fiu" or size != len(data) - stream.tell():
                                raise ValueError("수치 벡터와 일치하는 데이터만 등록할 수 있습니다.")
                        row.update(path=paths[original["path"]], payload=data, byte_count=len(data))
                    elif model is models.InputBlob:
                        if hashlib.sha256(row["text"].encode()).hexdigest() != row["sha256"] or len(row["text"]) != row["chars"]:
                            raise ValueError("직접 입력 원문의 해시가 일치하지 않습니다.")
                        if db.scalar(select(models.InputBlob.sha256).where(models.InputBlob.sha256 == row["sha256"])):
                            continue
                    if model in (models.RagWork, models.LabRun, models.Job, models.Experiment):
                        row["owner"] = account
                    if model in (models.Run, models.IndexVersionRecord):
                        row["created_by"] = account
                    if model in (models.RagWork, models.Experiment):
                        field = "state" if model is models.RagWork else "notes"
                        row[field] = {**(row.get(field) or {}), "local_origin": {
                            "bundle_sha256": digest, "source_id": original[next(iter(model.__table__.primary_key)).name],
                            "source_account": original.get("owner"), "exported_at": bundle.exported_at,
                            "source_code_sha": bundle.source_code_sha,
                            "registered_by": account, "registered_at": utcnow().isoformat()}}
                    if model is models.Job:
                        row["credential"] = None
                        if row["status"] in ("queued", "running"):
                            row.update(status="cancelled", error="로컬의 미완료 작업입니다. 등록 시 자동 실행하지 않습니다.")
                    if model is models.Experiment:
                        row["dataset_name"] = dataset_names.get(row["dataset_name"], row["dataset_name"])
                        if row["status"] != "done":
                            row.update(status="failed", error="로컬 미완료 실험입니다. 새 실험으로 재현하세요.")
                    db.add(model(**row))
            roots = rewrite(bundle.roots)
            receipt = {"works": roots.get("works", []), "experiments": roots.get("experiments", []),
                       "registered_by": account, "bundle_sha256": digest,
                       "counts": {table: len(rows) for table, rows in bundle.tables.items()}}
            write_json(receipt_path, receipt)
            return receipt
    except Exception:
        for path in created_files:
            path.unlink(missing_ok=True)
        raise
