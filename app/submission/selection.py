"""Validate and pin the team's saved RAG settings for one Portal evaluation."""
from __future__ import annotations

from sqlalchemy import select, update
from app.storage.models import AgentSubmission, Artifact, IndexVersionRecord, Job, RagWork, WorkOutput

import hashlib
import ipaddress
import re
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from app.config import (
    DEFAULT_GENERATION_MODEL,
    OPENAI_API_BASE_URL,
    CacheConfig,
    PipelineConfig,
    get_settings,
    stable_hash,
)
from sqlalchemy.exc import NoResultFound
from app.errors import Conflict
from app.experiments.workbench import records
from app.observability.tracer import new_id
from app.pipeline import stages
from app.pipeline.offline import Progress, build_index
from app.schemas.models import IndexVersion, utcnow
from app.storage import db
from app.storage.status import ACTIVE, IndexStatus
from app.workers import queue
from app.storage.artifacts import read_json, read_jsonl
from app.storage.index_records import get_index_row

GENERATION_MODEL = DEFAULT_GENERATION_MODEL
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536
INDEX_JOB = queue.BUILD_SUBMISSION_INDEX


@dataclass(frozen=True)
class OfficialDocument:
    document_id: str
    file_name: str
    aliases: tuple[str, ...]
    sha256: str
    pages: int

    @property
    def names(self) -> tuple[str, ...]:
        return (*self.aliases, self.file_name)


# Portal notice 529, BROTHER10-PUBLIC-v1. The lab already stores the same PDFs under shorter names.
OFFICIAL_DOCUMENTS = (
    OfficialDocument("MAN-INKJET-CVT830", "MAN-INKJET-CVT830.pdf", ("inkjet_dcpt830dw.pdf",),
                     "8887de50224f50958ce4652873feb1761904176854e3f70517e6710a9d401287", 466),
    OfficialDocument("MAN-LASER-CVL2508", "MAN-LASER-CVL2508.pdf", ("laser_dcpl2508dw.pdf",),
                     "b53fe97856ebb4cf5c7c1a1f0c21893452bd70337363a4e16e4f5b64e0992280", 633),
)
_INDEX_COLUMNS = ("index_version", "created_at", "embedding_dim", "chunk_count")
_CANDIDATE_COLUMNS = ("work_id", "name", "revision", "source_file", "updated_at")
_PRIVATE_NETWORKS = tuple(ipaddress.ip_network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_BLOCKED_PORTS = {22, 3389, 5432, 3306}


def _by_file() -> dict[str, OfficialDocument]:
    return {name: document for document in OFFICIAL_DOCUMENTS for name in document.names}


def official_document_id(source_file: str) -> str | None:
    document = _by_file().get(Path(source_file).name)
    return document.document_id if document else None


def _official_dataset_version(filenames: list[str] | tuple[str, ...]) -> str | None:
    by_file = _by_file()
    if (len(filenames) != len(OFFICIAL_DOCUMENTS) or any(name not in by_file for name in filenames)
            or {by_file[name].document_id for name in filenames} != {doc.document_id for doc in OFFICIAL_DOCUMENTS}):
        return None
    return "ds_" + stable_hash({name: by_file[name].sha256 for name in filenames}, 10)


def _official_datasets() -> tuple[str, ...]:
    """공식 문서를 저장된 이름 조합마다 묶은 데이터셋 버전 (같은 PDF 를 짧은 이름으로도 둔다)."""
    return tuple(_official_dataset_version(filenames)
                 for filenames in product(*(document.names for document in OFFICIAL_DOCUMENTS)))


def _fields(row: dict, names: tuple[str, ...]) -> dict:
    return {name: row[name] for name in names}


def _compile_work(work: dict) -> PipelineConfig:
    state = work["state"]
    settings = {key: stages.normalize(key, state["configs"][key]) for key in stages.BY_KEY}
    data = stages.single_index_config(PipelineConfig.model_validate(state["base"]),
                                      parse=settings["parse"], chunking=settings["chunking"],
                                      embedder=settings["embed"])
    # A Portal request runs its own question, with no saved output or prior question result reused.
    data["cache"]["enabled"] = False
    return PipelineConfig.model_validate(stages.apply(data, {key: settings[key] for key in stages.ONLINE}))


def _config_issues(cfg: PipelineConfig) -> list[dict[str, str]]:
    issues = []
    if cfg.generation.op != "openai" or cfg.generation.params["model"] != GENERATION_MODEL:
        issues.append({"code": "generation_model", "message": f"답변 생성은 OpenAI {GENERATION_MODEL}이어야 합니다."})
    embedder = cfg.indexes[0].embedder
    if (not embedder or embedder.op != "openai" or embedder.params["model"] != EMBEDDING_MODEL
            or embedder.params["dim"] not in (None, EMBEDDING_DIMENSIONS)):
        issues.append({"code": "embedding_model",
                       "message": f"문서 임베딩은 OpenAI {EMBEDDING_MODEL} ({EMBEDDING_DIMENSIONS}차원)이어야 합니다."})
    if not any(step.op == "citations" for step in cfg.validation):
        issues.append({"code": "citations", "message": "제출 답변의 문서와 쪽을 확인하려면 인용 검증을 켜세요."})
    return issues


def _require_config(cfg: PipelineConfig) -> None:
    if issues := _config_issues(cfg):
        raise ValueError(" ".join(issue["message"] for issue in issues))


@lru_cache(maxsize=16)
def _pdf_digest(path: Path, size: int, mtime_ns: int, ctime_ns: int) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _official_pdf_paths() -> list[Path]:
    directory = get_settings().pdf_dir
    paths = []
    for document in OFFICIAL_DOCUMENTS:
        for name in document.names:
            path = directory / name
            try:
                stat = path.stat()
                valid = _pdf_digest(path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) == document.sha256
            except OSError:
                continue
            if valid:
                paths.append(path)
                break
        else:
            raise ValueError(f"공식 PDF {document.file_name}의 SHA-256이 일치하는 파일이 필요합니다.")
    return paths


def _require_index_credentials(openai_api_key: str | None) -> None:
    settings = get_settings()
    if not openai_api_key and (not settings.openai_api_key
                              or settings.openai_base_url.rstrip("/") != OPENAI_API_BASE_URL):
        raise ValueError("공식 색인을 빌드하려면 접속 설정에 일반 OpenAI API 키를 입력하거나 서버의 색인용 키를 설정하세요.")


@lru_cache(maxsize=32)
def _vector_documents(db_path: Path, version: str, index_name: str, updated_at: str) -> frozenset[str]:
    return frozenset(row["source_file"] for row in read_jsonl(f"indexes/{version}/vector_manifest.jsonl")
                     if row["index"] == index_name)


def _matching_index(cfg: PipelineConfig, row: dict, *, work_id: str | None = None, official: bool = True) -> bool:
    if (row["status"] != IndexStatus.READY or row["work_id"] not in (None, work_id)
            or row["pipeline"] != cfg.index_part()):
        return False
    if official and (row["work_id"] is not None or row["embedding_dim"] != EMBEDDING_DIMENSIONS
                     or row["dataset_version"] not in _official_datasets()):
        return False
    version = row["index_version"]
    prefix = f"indexes/{version}/"
    records = db.rows(select(Artifact.path, Artifact.updated_at).where(Artifact.work_id == row["work_id"], Artifact.path.in_(
        tuple(prefix + name for name in ("manifest.json", "docs.jsonl", "chunks.jsonl", "vectors.npy", "vector_manifest.jsonl")))))
    if len(records) != 5:
        return False
    index_name = cfg.indexes[0].name
    try:
        manifest = read_json(f"{prefix}manifest.json")
        embed = manifest["indexes"][index_name]
        filenames = manifest["documents"]
        updated_at = next(record["updated_at"] for record in records if record["path"] == f"{prefix}vector_manifest.jsonl")
        expected_model = cfg.indexes[0].embedder.params.get("model") if cfg.indexes[0].embedder else None
        if cfg.indexes[0].embedder and cfg.indexes[0].embedder.op == "hash":
            expected_model = f"hash-{cfg.indexes[0].embedder.params.get('dim') or 256}"
        return (manifest["status"] == IndexStatus.READY and manifest["index_version"] == version
                and manifest["pipeline"] == row["pipeline"] and manifest["dataset_version"] == row["dataset_version"]
                and (not official or _official_dataset_version(filenames) == row["dataset_version"])
                and embed["model"] == expected_model and embed["dim"] == row["embedding_dim"] and embed["n"] > 0
                and _vector_documents(get_settings().db_path, version, index_name, updated_at) == frozenset(filenames))
    except (NoResultFound, FileNotFoundError, KeyError, TypeError, ValueError):
        return False


def _ready_indexes(cfg: PipelineConfig, work: dict | None = None) -> list[dict]:
    if work is None:
        rows = db.rows(select(IndexVersionRecord).where(IndexVersionRecord.work_id.is_(None),
            IndexVersionRecord.status == IndexStatus.READY, IndexVersionRecord.embedding_dim == EMBEDDING_DIMENSIONS,
            IndexVersionRecord.dataset_version.in_(_official_datasets()))
            .order_by(IndexVersionRecord.created_at.desc(), IndexVersionRecord.index_version.desc()))
        return [_fields(row, _INDEX_COLUMNS) for row in rows if _matching_index(cfg, row)]
    output = db.row(select(WorkOutput.payload).where(WorkOutput.work_id == work["work_id"],
        WorkOutput.attempt_id == work["state"]["outputs"].get("embed"), WorkOutput.stage == "embed"))
    current = (output or {}).get("payload", {}).get("index_version")
    rows = db.rows(select(IndexVersionRecord).where(IndexVersionRecord.status == IndexStatus.READY,
        IndexVersionRecord.work_id.is_(None) | ((IndexVersionRecord.work_id == work["work_id"])
                                               & (IndexVersionRecord.index_version == current)))
        .order_by(IndexVersionRecord.created_at.desc(), IndexVersionRecord.index_version.desc()))
    rows.sort(key=lambda row: row["index_version"] != current)
    result = []
    for row in rows:
        if not _matching_index(cfg, row, work_id=work["work_id"], official=False):
            continue
        documents = read_json(f"indexes/{row['index_version']}/manifest.json")["documents"]
        recognized = {official_document_id(name) for name in documents}
        warnings = []
        if not {doc.document_id for doc in OFFICIAL_DOCUMENTS} <= recognized:
            warnings.append({"code": "official_documents", "message": "공식 기준 설명서가 모두 포함되어 있지는 않습니다. 선택한 색인의 문서로 제출합니다."})
        extra = [name for name in documents if official_document_id(name) is None]
        if extra:
            warnings.append({"code": "additional_documents", "message":
                f"공식 기준 외 문서가 포함되어 있습니다: {', '.join(extra)}. 총 {len(documents)}개 문서를 그대로 사용합니다."})
        result.append({**_fields(row, _INDEX_COLUMNS), "scope": "work" if row["work_id"] else "shared",
                       "documents": documents, "warnings": warnings})
    return result


def _index_job(owner: str, work_id: str, revision: int) -> dict | None:
    return db.row(select(Job.job_id, Job.status, Job.progress, Job.error, Job.result).where(Job.kind == INDEX_JOB,
        Job.owner == owner, Job.payload["work_id"].as_string() == work_id, Job.payload["revision"].as_integer() == revision)
        .order_by(Job.created_at.desc()).limit(1))


def _portal_host(host: str, scheme: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return (scheme == "https" and not host.endswith((".local", ".localhost", ".internal", ".test", ".invalid"))
                and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9]{1,62}", host) is not None)
    if ip.is_global and not ip.is_multicast:
        return scheme == "https"
    return any(ip in network for network in _PRIVATE_NETWORKS)


def _submission_base_url() -> str:
    endpoint = get_settings().submission_base_url or ""
    message = "Portal에서 접속할 수 있는 제출 서버 주소를 경로 없이 설정하세요. 외부 주소는 HTTPS를 사용하세요."
    try:
        parsed = urlsplit(endpoint)
        port = parsed.port
    except ValueError:
        raise ValueError(message) from None
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment or port in _BLOCKED_PORTS | {0}
            or not _portal_host(parsed.hostname.rstrip("."), parsed.scheme)):
        raise ValueError(message)
    return endpoint.rstrip("/")


def _ready_to_activate(commit_sha: str | None) -> str:
    if not commit_sha or not re.fullmatch(r"[a-f0-9]{40}", commit_sha):
        raise ValueError("실행 중인 제출 코드의 커밋을 확인할 수 없습니다.")
    return _submission_base_url()


def _public_snapshot(snapshot: dict | None, owner: str) -> dict | None:
    if snapshot is None:
        return None
    return {**{key: value for key, value in snapshot.items() if key != "config"},
            "can_finish": snapshot["finished_at"] is None and snapshot["activated_by"] == owner}


def active_submission() -> dict | None:
    return db.row(select(AgentSubmission).where(AgentSubmission.finished_at.is_(None)))


def overview(owner: str) -> dict:
    candidates = db.rows(select(RagWork.work_id, RagWork.name, RagWork.revision, RagWork.source_file, RagWork.updated_at)
        .where(RagWork.owner == owner).order_by(RagWork.updated_at.desc(), RagWork.work_id.desc()))
    return {
        "active": _public_snapshot(active_submission(), owner),
        "candidates": candidates,
        "rules": {"generation_model": GENERATION_MODEL, "embedding_model": EMBEDDING_MODEL,
                  "embedding_dimensions": EMBEDDING_DIMENSIONS,
                  "documents": [{"document_id": doc.document_id, "file_name": doc.file_name,
                                 "sha256": doc.sha256, "pages": doc.pages} for doc in OFFICIAL_DOCUMENTS]},
    }


def candidate(work_id: str, owner: str, commit_sha: str | None) -> dict:
    work = records.get_record(work_id, owner)
    config, indexes, warnings = None, [], []
    try:
        cfg = _compile_work(work)
    except (NoResultFound, KeyError, TypeError, ValueError):
        issues = [{"code": "pipeline", "message": "저장된 단계 설정을 제출 파이프라인으로 만들 수 없습니다."}]
    else:
        config = cfg.model_dump(mode="json")
        issues = []
        messages = {
            "generation_model": f"답변 모델이 공식 기준(OpenAI {GENERATION_MODEL})과 다릅니다.",
            "embedding_model": f"임베딩 설정이 공식 기준(OpenAI {EMBEDDING_MODEL}, {EMBEDDING_DIMENSIONS}차원)과 다릅니다.",
            "citations": "인용 검증이 꺼져 있어 제출 답변의 문서·쪽 검증이 제한될 수 있습니다.",
        }
        warnings = [{"code": item["code"], "message": messages[item["code"]]} for item in _config_issues(cfg)]
        indexes = _ready_indexes(cfg, work)
        if not indexes:
            issues.append({"code": "index", "message": "사용할 수 있는 완료 색인이 없습니다. 단계별 RAG 작업의 임베딩을 완료하세요."})
    try:
        _ready_to_activate(commit_sha)
    except ValueError as exc:
        issues.append({"code": "deployment", "message": str(exc)})
    return {**_fields(work, _CANDIDATE_COLUMNS), "source_files": work["state"]["source_files"],
            "config": config, "eligible": bool(indexes) and not issues,
            "issues": issues, "warnings": warnings, "indexes": indexes, "can_build_index": False,
            "index_job": None}


def queue_official_index(work_id: str, revision: int, owner: str, openai_api_key: str | None) -> dict:
    with db.transaction():
        work = records.get_record(work_id, owner)
        records.check_revision(work, revision)
        cfg = _compile_work(work)
        _require_config(cfg)
        if _ready_indexes(cfg):
            raise Conflict("이 설정에 맞는 공식 공유 색인이 이미 있습니다.")
        existing = _index_job(owner, work_id, revision)
        if existing and existing["status"] in ACTIVE:
            return {"job_id": existing["job_id"]}
        _require_index_credentials(openai_api_key)
        _official_pdf_paths()
        job = queue.enqueue(INDEX_JOB, {"work_id": work_id, "revision": revision, "config_yaml": cfg.to_yaml()}, owner,
                            key=openai_api_key)
    return {"job_id": job["job_id"]}


def build_official_index(cfg: PipelineConfig, owner: str, *, progress: Progress,
                         openai_api_key: str | None = None) -> IndexVersion:
    _require_config(cfg)
    _require_index_credentials(openai_api_key)
    paths = _official_pdf_paths()
    build_config = cfg.model_copy(update={"cache": CacheConfig(index="write")})
    # The worker builds from private copies whose bytes were checked, even if a lab PDF is replaced mid-build.
    with TemporaryDirectory(prefix="official-submission-") as directory:
        copies = []
        for path in paths:
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != _by_file()[path.name].sha256:
                raise ValueError(f"공식 PDF {path.name}이(가) 바뀌었습니다.")
            copy = Path(directory) / path.name
            copy.write_bytes(data)
            copies.append(copy)
        result = build_index(build_config, owner, pdfs=copies, progress=progress, openai_api_key=openai_api_key)
    row = get_index_row(result.index_version)
    if row is None or not _matching_index(cfg, row):
        raise ValueError("빌드된 색인에서 공식 문서 두 개와 OpenAI 임베딩을 확인할 수 없습니다.")
    return result


def activate(work_id: str, revision: int, index_version: str, owner: str, commit_sha: str | None) -> dict:
    from app.submission.grading_key import grading_key_status

    endpoint = _ready_to_activate(commit_sha)
    try:
        key_ready = grading_key_status()
    except (OSError, RuntimeError, ValueError):
        raise ValueError("제출 서버의 채점용 OpenAI 키 상태를 확인할 수 없습니다.") from None
    if not key_ready:
        raise ValueError("채점용 OpenAI 키를 먼저 설정하세요.")
    with db.transaction():
        if active_submission():
            raise Conflict("이미 평가용 제출이 잠겨 있습니다. 평가 종료 후 새로 활성화하세요.")
        work = records.get_record(work_id, owner)
        records.check_revision(work, revision)
        cfg = _compile_work(work)
        if not any(row["index_version"] == index_version for row in _ready_indexes(cfg, work)):
            raise ValueError("현재 작업에서 사용할 수 있는 완료 색인을 선택하세요.")
        submission_id = new_id("sub")
        db.add(AgentSubmission(submission_id=submission_id, work_id=work_id, work_name=work["name"], revision=revision,
            index_version=index_version, commit_sha=commit_sha, config_hash=cfg.config_hash(), config=cfg.model_dump(),
            endpoint=endpoint, activated_at=utcnow().isoformat(), activated_by=owner))
        return _public_snapshot(active_submission(), owner)


def finish(submission_id: str, owner: str) -> dict:
    with db.transaction() as session:
        active = active_submission()
        if active is None or active["submission_id"] != submission_id:
            raise Conflict("현재 활성 제출이 아닙니다.")
        if active["activated_by"] != owner:
            raise PermissionError("활성화한 계정만 Portal 평가를 종료할 수 있습니다.")
        finished_at = utcnow().isoformat()
        session.execute(update(AgentSubmission).where(AgentSubmission.submission_id == submission_id)
                     .values(finished_at=finished_at, finished_by=owner))
        return _public_snapshot({**active, "finished_at": finished_at, "finished_by": owner}, owner)
