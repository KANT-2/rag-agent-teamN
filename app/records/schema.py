"""Experiment record format (brother-lab/record@1).

One record = one directory. `record.json` lists every other file with its SHA-256, size and JSONL row count,
so a record can be verified on its own and stored content-addressed on the server. See docs/agent-platform.md.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA = "brother-lab/record@1"
MANIFEST = "record.json"
MAX_MANIFEST = 4 * 1024 * 1024
MAX_FILES = 10000
SHA256 = r"^[0-9a-f]{64}$"
COMMIT = r"^[0-9a-f]{40}$"
RECORD_ID = re.compile(r"^rec_[0-9]{8}T[0-9]{6}_[0-9a-f]{8}$")
# Relative POSIX paths of lowercase-ish segments. No "..", no absolute paths, no hidden files.
FILE_PATH = re.compile(r"^(?!.*\.\.)(?!/)[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-.]+)*\.(json|jsonl|yaml|diff|md|npy|csv|txt|log|py)$")
AGENT_TOOLS = ("claude-code", "codex", "human", "legacy")
TEXT_SUFFIXES = (".json", ".jsonl", ".yaml", ".diff", ".md", ".csv", ".txt", ".log", ".py")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FileEntry(Strict):
    sha256: str = Field(pattern=SHA256)
    bytes: int = Field(ge=0)
    rows: int | None = Field(default=None, ge=0)  # JSONL only


class Agent(Strict):
    tool: Literal["claude-code", "codex", "human", "legacy"]
    model: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=500)  # e.g. "migrated from web experiment exp_…"


class Code(Strict):
    commit: str | None = Field(default=None, pattern=COMMIT)
    branch: str | None = Field(default=None, max_length=200)
    dirty: bool = False
    diff_sha256: str | None = Field(default=None, pattern=SHA256)


class Dataset(Strict):
    name: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=80)
    cases: int = Field(ge=0)


class Document(Strict):
    file: str = Field(min_length=1, max_length=200)
    sha256: str | None = Field(default=None, pattern=SHA256)

    @field_validator("file")
    @classmethod
    def _plain_name(cls, value: str) -> str:
        if "/" in value or "\\" in value or value.startswith("."):
            raise ValueError("문서는 경로가 아닌 파일명이어야 합니다.")
        return value


class IndexInfo(Strict):
    index_version: str = Field(min_length=1, max_length=80)
    chunks: int | None = Field(default=None, ge=0)
    dim: int | None = Field(default=None, ge=0)


class Environment(Strict):
    python: str | None = Field(default=None, max_length=40)
    requirements_sha256: str | None = Field(default=None, pattern=SHA256)


class Manifest(Strict):
    schema_: Literal["brother-lab/record@1"] = Field(alias="schema", default=SCHEMA)
    record_id: str
    kind: Literal["evaluation", "attachment"] = "evaluation"  # attachment: legacy files without a runnable config
    title: str = Field(min_length=1, max_length=200)
    created_at: datetime
    author: str = Field(min_length=1, max_length=200)
    agent: Agent | None = None  # Accept older records; new records omit tool/model identity.
    parent: str | None = None
    hypothesis: str = Field(default="", max_length=20000)
    conclusion: str = Field(default="", max_length=20000)
    code: Code = Code()
    config_hash: str | None = Field(default=None, max_length=64)
    dataset: Dataset | None = None
    documents: list[Document] = []
    index: IndexInfo | None = None
    generate: bool = True
    repeats: int = Field(default=1, ge=1, le=20)
    environment: Environment = Environment()
    metrics: dict[str, Any] = {}
    source: dict[str, Any] = {}  # where a migrated record came from (experiment id, work id, folder)
    files: dict[str, FileEntry]
    reproduce: list[str] = []

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @field_validator("record_id", "parent")
    @classmethod
    def _record_id(cls, value: str | None) -> str | None:
        if value is not None and not (RECORD_ID.fullmatch(value) or re.fullmatch(SHA256, value)):
            raise ValueError("replay ID는 64자리 SHA-256입니다. 기존 rec_YYYYMMDDTHHMMSS_xxxxxxxx ID도 읽을 수 있습니다.")
        return value

    @field_validator("files")
    @classmethod
    def _paths(cls, value: dict[str, FileEntry]) -> dict[str, FileEntry]:
        if len(value) > MAX_FILES:
            raise ValueError(f"파일은 최대 {MAX_FILES}개입니다.")
        for path in value:
            if path == MANIFEST or not FILE_PATH.match(path) or any(part.startswith(".") for part in path.split("/")):
                raise ValueError(f"허용하지 않는 파일 경로: {path}")
        return value

    def dump(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)

    @property
    def runnable(self) -> bool:
        return self.kind == "evaluation" and "config.yaml" in self.files and "dataset.jsonl" in self.files
