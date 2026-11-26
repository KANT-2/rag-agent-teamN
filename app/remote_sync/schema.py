"""Strict transport metadata and inert ORM row schemas (no operator instantiation)."""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator
from sqlalchemy import Float, Integer, JSON

from app.storage.models import (Artifact, Experiment, ExperimentNote, EvalResult, IndexVersionRecord,
    InputBlob, LabRun, NoteRevision, RagWork, Run, StageTrace, WorkOutput, WorkTrace)

FORMAT_VERSION = 1
MAX_MANIFEST = 4 * 1024 * 1024
MAX_ITEMS = 10000
MAX_FILES = 12000
KINDS = {"parsing": LabRun, "chunking": LabRun, "embedding": LabRun, "search": LabRun,
         "index": IndexVersionRecord, "experiment": Experiment, "run": Run, "trace": StageTrace,
         "work": RagWork, "output": WorkOutput, "work_trace": WorkTrace, "input": InputBlob,
         "artifact": Artifact}
STAGES = {"parsing": "pdf", "chunking": "chunking", "embedding": "embedding", "search": "retrieval"}
SHA = r"^[0-9a-f]{64}$"
SAFE_ID = re.compile(r"^[\w.\-]{1,200}$", re.UNICODE)
FILE_NAME = re.compile(r"^files/[0-9]{5}\.(json|jsonl|npy)$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Source(Strict):
    git_sha: str | None = Field(default=None, max_length=64)
    device: str = Field(min_length=1, max_length=120)


class Uploader(Strict):
    owner: str = Field(max_length=320)
    nickname: str = Field(default="", max_length=120)


class Pdf(Strict):
    filename: str = Field(min_length=5, max_length=255)
    sha256: str = Field(pattern=SHA)

    @model_validator(mode="after")
    def safe(self):
        if any(c in self.filename for c in ("/", "\\", "\0")) or not self.filename.lower().endswith(".pdf"):
            raise ValueError("PDF 이름이 올바르지 않습니다.")
        return self


class File(Strict):
    path: str = Field(pattern=FILE_NAME.pattern)
    sha256: str = Field(pattern=SHA)
    size: int = Field(ge=0)


class Embedding(Strict):
    index: str = Field(default="chunk", max_length=120)
    op: str = Field(max_length=120)
    model: str = Field(min_length=1, max_length=500)
    dimension: int = Field(ge=1, le=65536)


class ArtifactMeta(Strict):
    category: Literal["parsed", "indexes", "runs", "traces", "experiments"]
    format: Literal["json", "jsonl", "npy"]
    work_id: str | None
    updated_at: str


class StepData(Strict):
    op: str = Field(min_length=1, max_length=120)
    params: dict[str, Any] = Field(default_factory=dict)


class LevelData(Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    within: str | None = None
    steps: list[StepData] = Field(min_length=1, max_length=100)


class ChunkData(Strict):
    skip_front_matter: bool = True
    stream: StepData | None = None
    levels: list[LevelData] = Field(min_length=1, max_length=100)


class IndexData(Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    level: str
    represent: StepData
    embedder: StepData | None


class OfflineData(Strict):
    parse: StepData
    chunking: ChunkData
    indexes: list[IndexData] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def levels(self):
        parents = {level.name: level.within for level in self.chunking.levels}
        if len(parents) != len(self.chunking.levels) or len({i.name for i in self.indexes}) != len(self.indexes):
            raise ValueError("중복된 청킹 계층·색인 이름이 있습니다.")
        for level in parents:
            seen, current = set(), level
            while current is not None:
                if current in seen or current not in parents:
                    raise ValueError("청킹 계층의 의존 관계가 올바르지 않습니다.")
                seen.add(current)
                current = parents[current]
        if any(index.level not in parents for index in self.indexes):
            raise ValueError("색인의 청킹 계층이 없습니다.")
        return self


class EmbeddingSettings(Strict):
    embed: StepData
    level: str | None = None


class WorkState(Strict):
    base: dict[str, Any]
    configs: dict[str, Any]
    outputs: dict[str, str]
    source_files: list[str] = Field(min_length=1, max_length=1000)
    configured: list[str] = Field(default_factory=list)


class Item(Strict):
    key: str = Field(min_length=1, max_length=1500)
    kind: Literal["parsing", "chunking", "embedding", "search", "index", "experiment", "run", "trace",
                  "work", "output", "work_trace", "input", "artifact"]
    original_id: str = Field(min_length=1, max_length=1200)
    content_hash: str = Field(pattern=SHA)
    dependencies: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    files: list[File] = Field(min_length=1, max_length=2)
    settings: dict[str, Any] = Field(default_factory=dict)
    config_hash: str = Field(pattern=SHA)
    embeddings: list[Embedding] = Field(default_factory=list, max_length=100)
    pdfs: list[Pdf] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def identity(self):
        if self.key != f"{self.kind}:{self.original_id}":
            raise ValueError("항목 종류와 ID가 맞지 않습니다.")
        if self.kind == "index":
            OfflineData.model_validate(self.settings)
        if self.kind == "embedding":
            EmbeddingSettings.model_validate(self.settings)
        if self.kind == "artifact":
            ArtifactMeta.model_validate(self.settings)
            safe_artifact(self.original_id)
        elif not SAFE_ID.fullmatch(self.original_id) or self.original_id in {".", ".."}:
            raise ValueError("항목 ID가 올바르지 않습니다.")
        if self.config_hash != digest(self.settings):
            raise ValueError("설정 해시가 맞지 않습니다.")
        return self


class Manifest(Strict):
    format_version: int
    created_at: str = Field(max_length=80)
    source: Source
    uploader: Uploader
    items: list[Item] = Field(min_length=1, max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def unique(self):
        pdfs = {}
        for item in self.items:
            for pdf in item.pdfs:
                if pdf.filename in pdfs and pdfs[pdf.filename] != pdf.sha256:
                    raise ValueError("같은 PDF 이름에 서로 다른 내용 해시가 있습니다.")
                pdfs[pdf.filename] = pdf.sha256
        keys = [i.key for i in self.items]
        if len({i.original_id for i in self.items}) != len(self.items):
            raise ValueError("서로 다른 종류에 중복된 원래 ID가 있습니다.")
        files = [f.path for i in self.items for f in i.files]
        if len(keys) != len(set(keys)) or len(files) != len(set(files)) or len(files) > MAX_FILES:
            raise ValueError("묶음에 중복 항목·파일이 있습니다.")
        if any(d not in keys for i in self.items for d in i.dependencies):
            raise ValueError("묶음에 필요한 의존 결과가 빠졌습니다.")
        return self


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def content_hash(item: Item) -> str:
    value = item.model_dump(exclude={"content_hash"})
    value["files"] = [{"sha256": f.sha256, "size": f.size, "format": f.path.rsplit(".", 1)[-1]} for f in item.files]
    return digest(value)


def content_hashes(items: list[Item]) -> dict[str, str]:
    """Hash the complete dependency closure using non-recursive seeds; cycles are permitted.

    Index identity therefore includes its vector bytes, and a changed dependency cannot
    accidentally reuse an older index or experiment with the same record metadata.
    """
    seeds = {i.key: content_hash(i) for i in items}
    edges = {i.key: i.dependencies for i in items}
    result = {}
    for item in items:
        seen, pending = set(), [item.key]
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            pending.extend(d for d in edges[key] if d not in seen)
        result[item.key] = digest({"root": item.key, "items": {key: seeds[key] for key in sorted(seen)}})
    return result


def safe_artifact(path: str) -> str:
    parts = path.split("/")
    if (len(parts) < 2 or parts[0] not in {"parsed", "indexes", "runs", "traces", "experiments"}
            or any(p in {"", ".", ".."} or len(p) > 255 or "\\" in p
                   or any(ord(c) < 32 for c in p) for p in parts)
            or path.rsplit(".", 1)[-1] not in {"json", "jsonl", "npy"}):
        raise ValueError("허용하지 않는 산출물 경로입니다.")
    return path


def json_loads(raw: bytes):
    def pairs(values):
        out = {}
        for k, v in values:
            if k in out:
                raise ValueError("JSON에 중복된 키가 있습니다.")
            out[k] = v
        return out
    def number(value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("JSON 숫자가 올바르지 않습니다.")
        return result
    try:
        result = json.loads(raw, object_pairs_hook=pairs, parse_float=number, parse_constant=lambda _: (_ for _ in ()).throw(
            ValueError("JSON 숫자가 올바르지 않습니다.")))
        pending = [(result, 0)]
        while pending:
            value, depth = pending.pop()
            if depth > 64:
                raise ValueError("JSON 구조가 너무 깊습니다.")
            if isinstance(value, (dict, list)):
                children = value.values() if isinstance(value, dict) else value
                pending.extend((child, depth + 1) for child in children)
        return result
    except (RecursionError, UnicodeError) as exc:
        raise ValueError("JSON 구조 또는 인코딩이 올바르지 않습니다.") from exc


def _row_schema(model):
    fields = {}
    for col in model.__table__.columns:
        if isinstance(col.type, JSON):
            t = Any
        else:
            t = int if isinstance(col.type, Integer) else float if isinstance(col.type, Float) else str
            if col.nullable:
                t = t | None
        fields[col.key] = (t, ...)
    return create_model(f"{model.__name__}Transfer", __base__=Strict, **fields)


ROW_SCHEMAS = {m: _row_schema(m) for m in set(KINDS.values()) - {Artifact}}
ROW_SCHEMAS.update({m: _row_schema(m) for m in (ExperimentNote, NoteRevision, EvalResult)})


def validate_record(model, row: dict) -> dict:
    value = ROW_SCHEMAS[model].model_validate(row).model_dump()
    states = {IndexVersionRecord: {"ready", "failed"}, Experiment: {"done", "failed"},
              Run: {"ok", "error", "cancelled"}, StageTrace: {"ok", "error", "cancelled"}}
    if model in states and value["status"] not in states[model]:
        raise ValueError("저장 결과의 상태가 올바르지 않습니다.")
    shapes = {IndexVersionRecord: {"pipeline": dict}, LabRun: {"inputs": dict, "payload": dict},
        Experiment: {"changed_fields": dict, "summary": dict, "notes": dict}, Run: {"summary": dict},
        RagWork: {"state": dict, "comparison": dict}, WorkOutput: {"config": dict, "summary": dict,
            "payload": dict, "inputs": dict}, StageTrace: {"artifacts": list, "depends_on": list},
        ExperimentNote: {"content": dict}, NoteRevision: {"content": dict}, EvalResult: {"result": dict}}
    if model == RagWork:
        WorkState.model_validate(value["state"])
        from app.pipeline.stages import BY_KEY
        if set(BY_KEY) - set(value["state"]["configs"]):
            raise ValueError("작업 단계 설정이 빠졌습니다.")
    for field, shape in shapes.get(model, {}).items():
        if value[field] is not None and not isinstance(value[field], shape):
            raise ValueError(f"{model.__name__}.{field} JSON 구조가 올바르지 않습니다.")
    return value


def pipeline_yaml(text: str) -> dict:
    """Inert configuration parsing: reject YAML object tags, aliases and recursive graphs."""
    import yaml
    try:
        for number, token in enumerate(yaml.scan(text)):
            if number > 100000 or isinstance(token, (yaml.AliasToken, yaml.AnchorToken, yaml.TagToken)):
                raise ValueError("실험 설정에는 YAML 별칭·객체 태그를 사용할 수 없습니다.")
        value = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ValueError("실험 설정 YAML 형식이 올바르지 않습니다.") from None
    if not isinstance(value, dict):
        raise ValueError("실험 설정은 객체여야 합니다.")
    return value
