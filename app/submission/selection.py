"""Validate a pinned experiment record and lock it for one Portal evaluation (docs/agent-platform.md)."""
from __future__ import annotations

from sqlalchemy import select, update
from app.storage.models import AgentSubmission, Artifact, Job

import hashlib
import json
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
from app.observability.tracer import new_id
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


def record_config(record_id: str) -> tuple[dict, PipelineConfig]:
    """The pinned record and the exact pipeline it evaluated. A Portal request runs its own question,
    so no cached stage output is reused (cache does not change config_hash)."""
    from app.records import store
    record = store.get_record(record_id)
    if record["kind"] != "evaluation" or record["reproduction_of"]:
        raise Conflict("평가 기록만 제출할 수 있습니다.")
    if not record["pinned_at"]:
        raise Conflict("제출하려면 먼저 기록을 제출 후보로 고정하세요.")
    text = store.config_text(record_id)
    if text is None:
        raise Conflict("기록에 config.yaml 이 없습니다.")
    cfg = PipelineConfig.from_yaml_str(text)
    if cfg.config_hash() != record["config_hash"]:
        raise Conflict("config.yaml 이 기록의 config_hash 와 다릅니다.")
    cfg.cache.enabled = False
    return record, cfg


def code_issue(record: dict, commit_sha: str | None) -> dict | None:
    """The deployed code must be the record's code (its commit plus code.diff), compared by git tree."""
    from app.records import gitrepo, store
    code = record["manifest"].get("code") or {}
    if not code.get("commit"):
        return {"code": "code", "message": "기록에 코드 커밋이 없어 배포 코드와 맞출 수 없습니다."}
    if not commit_sha:
        return None  # reported by the deployment check
    try:
        diff = store.file_path(record["record_id"], "code.diff").read_bytes() if code.get("dirty") else None
        same = _fingerprint(code["commit"], diff) == _fingerprint(commit_sha, None)
    except (gitrepo.GitError, NoResultFound, OSError) as exc:
        return {"code": "code", "message": f"배포 코드와 기록 코드를 비교하지 못했습니다: {exc}"}
    if same:
        return None
    target = code["commit"][:12] + (" + code.diff" if code.get("dirty") else "")
    return {"code": "code", "message": f"배포된 커밋 {commit_sha[:12]} 의 코드가 기록의 코드({target})와 다릅니다. "
                                       "기록의 코드를 커밋해 제출 서버에 배포하세요."}


@lru_cache(maxsize=64)
def _fingerprint(commit: str, diff: bytes | None) -> str:
    from app.records.gitrepo import code_fingerprint
    return code_fingerprint(commit, diff)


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


def _matching_index(cfg: PipelineConfig, row: dict) -> bool:
    """A shared index built from the official documents with the official embedding, matching `cfg`."""
    if (row["status"] != IndexStatus.READY or row["work_id"] is not None or row["pipeline"] != cfg.index_part()
            or row["embedding_dim"] != EMBEDDING_DIMENSIONS or row["dataset_version"] not in _official_datasets()):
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
                and _official_dataset_version(filenames) == row["dataset_version"]
                and embed["model"] == expected_model and embed["dim"] == row["embedding_dim"] and embed["n"] > 0
                and _vector_documents(get_settings().db_path, version, index_name, updated_at) == frozenset(filenames))
    except (NoResultFound, FileNotFoundError, KeyError, TypeError, ValueError):
        return False


def record_index(record: dict, cfg: PipelineConfig) -> dict | None:
    """The index the record evaluated, if this server has it ready. Index ids are derived from the index config
    and the PDF bytes, so the same id means the same corpus and chunking."""
    from app.replays.store import graph
    from app.replays.cache import cache_key
    expected = cache_key(record) if graph(record) else (record["manifest"].get("index") or {}).get("index_version")
    row = get_index_row(expected) if expected else None
    if row is None or row["status"] != IndexStatus.READY or row["pipeline"] != cfg.index_part():
        return None
    documents = read_json(f"indexes/{expected}/manifest.json").get("documents", [])
    return {**_fields(row, _INDEX_COLUMNS), "scope": "record", "documents": documents}


def _document_warnings(documents: list[str]) -> list[dict[str, str]]:
    recognized = {official_document_id(name) for name in documents}
    warnings = []
    if not {doc.document_id for doc in OFFICIAL_DOCUMENTS} <= recognized:
        warnings.append({"code": "official_documents", "message": "공식 기준 설명서가 모두 포함되어 있지는 않습니다. 기록의 문서로 제출합니다."})
    if extra := [name for name in documents if official_document_id(name) is None]:
        warnings.append({"code": "additional_documents", "message":
            f"공식 기준 외 문서가 포함되어 있습니다: {', '.join(extra)}. 총 {len(documents)}개 문서를 그대로 사용합니다."})
    return warnings


def install_record_index(record_id: str, owner: str, *, progress: Progress,
                         openai_api_key: str | None = None) -> IndexVersion | dict:
    """Make the record's index ready on this server: install its committed chunks and vectors as they are,
    or (without Git LFS content) rebuild from the same PDFs and require the same index id."""
    from app.records import store
    from app.storage.artifacts import _write
    from app.storage.models import IndexVersionRecord as Row
    record, cfg = record_config(record_id)
    from app.replays.store import graph
    if graph(record):
        from app.replays.cache import ensure
        version = ensure(record_id, owner, progress)
        return {"index_version": version, "installed": True}
    manifest = record["manifest"]
    expected = (manifest.get("index") or {}).get("index_version")
    if not expected:
        raise ValueError("기록에 색인 정보가 없습니다.")
    if record_index(record, cfg):
        return {"index_version": expected, "installed": False}
    names = [p for p in manifest["files"] if p.startswith("index/") and p not in ("index/index_version.json", "index/build_trace.jsonl")]
    try:
        progress("기록의 색인 파일 읽기")
        meta = json.loads(store.file_path(record_id, "index/index_version.json").read_text(encoding="utf-8"))
        payloads = {name: store.file_path(record_id, name).read_bytes() for name in names}
    except (Conflict, NoResultFound) as exc:
        raise ValueError(f"저장된 청크·벡터를 읽지 못했습니다. Git LFS 동기화를 확인하세요: {exc}") from exc
    if meta["index_version"] != expected or meta["pipeline"] != cfg.index_part():
        raise ValueError("기록의 색인 파일이 기록 설정과 맞지 않습니다.")
    with db.transaction():
        for name, data in payloads.items():
            _write(f"indexes/{expected}/{name.removeprefix('index/')}", data)
        db.add(Row(index_version=expected, created_at=utcnow().isoformat(), created_by=owner,
                   dataset_version=meta["dataset_version"], pipeline=meta["pipeline"], chunk_count=meta["chunk_count"],
                   embedding_dim=meta["embedding_dim"], status=IndexStatus.READY, git_commit_sha=meta.get("git_commit_sha")))
    progress("벡터 저장소 복원")
    from app.pipeline.index_store import ensure_vector_index
    ensure_vector_index(expected)
    return {"index_version": expected, "installed": True}


def _rebuild_record_index(record: dict, cfg: PipelineConfig, expected: str, owner: str, progress: Progress,
                          openai_api_key: str | None) -> IndexVersion:
    from app.core.parsing.pymupdf_parser import file_sha256
    from app.pipeline.offline import list_pdfs
    by_hash = {file_sha256(path): path for path in list_pdfs()}
    pdfs = []
    for document in record["manifest"].get("documents", []):
        path = by_hash.get(document.get("sha256"))
        if path is None:
            raise ValueError(f"서버에 기록과 같은 내용의 PDF가 없습니다: {document['file']}")
        pdfs.append(path)
    result = build_index(cfg.model_copy(update={"cache": CacheConfig(index="write")}), owner, pdfs=pdfs,
                         progress=progress, openai_api_key=openai_api_key)
    if result.index_version != expected:
        raise ValueError(f"다시 만든 색인({result.index_version})이 기록의 색인({expected})과 다릅니다.")
    return result


def _index_job(record_id: str) -> dict | None:
    return db.row(select(Job.job_id, Job.status, Job.progress, Job.error, Job.result).where(Job.kind == INDEX_JOB,
        Job.payload["record_id"].as_string() == record_id).order_by(Job.created_at.desc()).limit(1))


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
    from app.records import store
    pinned = store.list_records(pinned=True, limit=store.LIST_LIMIT)["records"]
    return {
        "active": _public_snapshot(active_submission(), owner),
        "candidates": [{k: r[k] for k in ("record_id", "title", "owner", "shared_by", "dataset_name", "metrics",
                                          "reproduction", "pinned_at", "pinned_by", "commit_sha", "dirty")} for r in pinned],
        "rules": {"generation_model": GENERATION_MODEL, "embedding_model": EMBEDDING_MODEL,
                  "embedding_dimensions": EMBEDDING_DIMENSIONS,
                  "documents": [{"document_id": doc.document_id, "file_name": doc.file_name,
                                 "sha256": doc.sha256, "pages": doc.pages} for doc in OFFICIAL_DOCUMENTS]},
    }


def candidate(record_id: str, owner: str, commit_sha: str | None) -> dict:
    record, cfg = record_config(record_id)
    issues = []
    if issue := code_issue(record, commit_sha):
        issues.append(issue)
    try:
        _ready_to_activate(commit_sha)
    except ValueError as exc:
        issues.append({"code": "deployment", "message": str(exc)})
    # Differences from the official models or corpus are warnings: the record is submitted as evaluated.
    warnings = [{"code": item["code"], "message": item["message"]} for item in _config_issues(cfg)]
    if record["reproduction"] != "reproduced":
        warnings.append({"code": "reproduction", "message": f"서버 재현이 확인되지 않은 기록입니다. 고정 사유: {record['pin_reason'] or '-'}"})
    index = record_index(record, cfg)
    if index:
        index["warnings"] = _document_warnings(index["documents"])
    else:
        issues.append({"code": "index", "message": "기록의 색인이 이 서버에 없습니다. 색인 준비를 실행하세요."})
    job = _index_job(record_id)
    return {"record_id": record_id, "title": record["title"], "commit_sha": record["commit_sha"], "dirty": record["dirty"],
            "deployed_commit": commit_sha, "config_hash": record["config_hash"], "config": cfg.model_dump(mode="json"),
            "eligible": not issues, "issues": issues, "warnings": warnings, "indexes": [index] if index else [],
            "can_build_index": index is None and bool((record["manifest"].get("index") or {}).get("index_version"))
                               and not (job and job["status"] in ACTIVE),
            "index_job": job}


def queue_official_index(record_id: str, owner: str, openai_api_key: str | None) -> dict:
    with db.transaction():
        record, cfg = record_config(record_id)
        if record_index(record, cfg):
            raise Conflict("기록의 색인이 이미 준비되어 있습니다.")
        existing = _index_job(record_id)
        if existing and existing["status"] in ACTIVE:
            return {"job_id": existing["job_id"]}
        job = queue.enqueue(INDEX_JOB, {"record_id": record_id, "config_yaml": cfg.to_yaml()}, owner, key=openai_api_key)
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


def activate(record_id: str, index_version: str, owner: str, commit_sha: str | None) -> dict:
    from app.submission.grading_key import grading_key_status

    endpoint = _ready_to_activate(commit_sha)
    try:
        key_ready = grading_key_status()
    except (OSError, RuntimeError, ValueError):
        raise ValueError("제출 서버의 채점용 OpenAI 키 상태를 확인할 수 없습니다.") from None
    if not key_ready:
        raise ValueError("채점용 OpenAI 키를 먼저 설정하세요.")
    record, cfg = record_config(record_id)
    if issue := code_issue(record, commit_sha):
        raise Conflict(issue["message"])
    with db.transaction():
        if active_submission():
            raise Conflict("이미 평가용 제출이 잠겨 있습니다. 평가 종료 후 새로 활성화하세요.")
        index = record_index(record, cfg)
        if index is None or index["index_version"] != index_version:
            raise ValueError("기록이 평가한 색인을 준비한 뒤 선택하세요.")
        submission_id = new_id("sub")
        from app.replays.cache import pin
        pin(index_version, 'submission', submission_id)
        db.add(AgentSubmission(submission_id=submission_id, work_id=record_id, work_name=record["title"], revision=0,
            index_version=index_version, commit_sha=commit_sha, config_hash=cfg.config_hash(), config=cfg.model_dump(),
            endpoint=endpoint, activated_at=utcnow().isoformat(), activated_by=owner, record_id=record_id))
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
