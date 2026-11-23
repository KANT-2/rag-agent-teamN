"""Validate and pin the team's saved RAG settings for one Portal evaluation."""
from __future__ import annotations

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
    OPENAI_API_BASE_URL,
    CacheConfig,
    PipelineConfig,
    get_settings,
    stable_hash,
)
from app.errors import Conflict
from app.experiments import workbench
from app.observability.tracer import new_id
from app.pipeline import stages
from app.pipeline.offline import Progress, build_index, get_index_row
from app.pipeline.work_steps import work_source_files
from app.schemas.models import IndexVersion, utcnow
from app.storage import credentials, db
from app.storage.artifacts import read_json, read_jsonl

GENERATION_MODEL = "gpt-6-luna"
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536
INDEX_JOB = "build_submission_index"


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
_DOCUMENT_IDS = frozenset(document.document_id for document in OFFICIAL_DOCUMENTS)
_BY_FILE = {name: document for document in OFFICIAL_DOCUMENTS for name in document.names}
_INDEX_COLUMNS = ("index_version", "created_at", "embedding_dim", "chunk_count")
_CANDIDATE_COLUMNS = ("work_id", "name", "revision", "source_file", "updated_at")
_PRIVATE_NETWORKS = tuple(ipaddress.ip_network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_BLOCKED_PORTS = {22, 3389, 5432, 3306}


def official_document_id(source_file: str) -> str | None:
    document = _BY_FILE.get(Path(source_file).name)
    return document.document_id if document else None


def _official_dataset_version(filenames: list[str] | tuple[str, ...]) -> str | None:
    if (len(filenames) != len(OFFICIAL_DOCUMENTS) or any(name not in _BY_FILE for name in filenames)
            or {_BY_FILE[name].document_id for name in filenames} != _DOCUMENT_IDS):
        return None
    return "ds_" + stable_hash({name: _BY_FILE[name].sha256 for name in filenames}, 10)


_OFFICIAL_DATASETS = tuple(_official_dataset_version(filenames) for filenames in
                           product(*(document.names for document in OFFICIAL_DOCUMENTS)))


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


def _matching_index(cfg: PipelineConfig, row: dict) -> bool:
    if (row["status"] != "ready" or row["work_id"] is not None or row["embedding_dim"] != EMBEDDING_DIMENSIONS
            or row["dataset_version"] not in _OFFICIAL_DATASETS or row["pipeline"] != cfg.index_part()):
        return False
    version = row["index_version"]
    prefix = f"indexes/{version}/"
    records = db.get_conn().execute(
        "SELECT path, updated_at FROM artifacts WHERE work_id IS NULL AND path IN (?, ?, ?, ?, ?)",
        tuple(prefix + name for name in ("manifest.json", "docs.jsonl", "chunks.jsonl", "vectors.npy", "vector_manifest.jsonl")),
    ).fetchall()
    if len(records) != 5:
        return False
    index_name = cfg.indexes[0].name
    try:
        manifest = read_json(f"{prefix}manifest.json")
        embed = manifest["indexes"][index_name]
        filenames = manifest["documents"]
        updated_at = next(record["updated_at"] for record in records if record["path"] == f"{prefix}vector_manifest.jsonl")
        return (manifest["status"] == "ready" and manifest["index_version"] == version
                and manifest["pipeline"] == row["pipeline"] and manifest["dataset_version"] == row["dataset_version"]
                and _official_dataset_version(filenames) == row["dataset_version"]
                and embed["model"] == EMBEDDING_MODEL and embed["dim"] == EMBEDDING_DIMENSIONS and embed["n"] > 0
                and _vector_documents(get_settings().db_path, version, index_name, updated_at) == frozenset(filenames))
    except (FileNotFoundError, KeyError, TypeError, ValueError):
        return False


def _ready_indexes(cfg: PipelineConfig) -> list[dict]:
    placeholders = ", ".join("?" for _ in _OFFICIAL_DATASETS)
    rows = db.query(
        f"SELECT * FROM index_versions WHERE work_id IS NULL AND status='ready' AND embedding_dim=? "
        f"AND dataset_version IN ({placeholders}) ORDER BY created_at DESC, index_version DESC",
        (EMBEDDING_DIMENSIONS, *_OFFICIAL_DATASETS), ("pipeline",),
    )
    return [_fields(row, _INDEX_COLUMNS) for row in rows if _matching_index(cfg, row)]


def _index_job(owner: str, work_id: str, revision: int) -> dict | None:
    row = db.get_conn().execute(
        "SELECT job_id, status, progress, error, result FROM jobs WHERE kind=? AND created_by=? "
        "AND json_extract(payload, '$.work_id')=? AND json_extract(payload, '$.revision')=? "
        "ORDER BY created_at DESC LIMIT 1",
        (INDEX_JOB, owner, work_id, revision),
    ).fetchone()
    return db.row_to_dict(row, ("result",))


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
    row = db.get_conn().execute("SELECT * FROM agent_submissions WHERE finished_at IS NULL").fetchone()
    return db.row_to_dict(row, ("config",))


def overview(owner: str) -> dict:
    candidates = db.query("SELECT work_id, name, revision, source_file, updated_at FROM rag_work "
                          "WHERE owner=? ORDER BY updated_at DESC, work_id DESC", (owner,))
    return {
        "active": _public_snapshot(active_submission(), owner),
        "candidates": candidates,
        "rules": {"generation_model": GENERATION_MODEL, "embedding_model": EMBEDDING_MODEL,
                  "embedding_dimensions": EMBEDDING_DIMENSIONS,
                  "documents": [{"document_id": doc.document_id, "file_name": doc.file_name,
                                 "sha256": doc.sha256, "pages": doc.pages} for doc in OFFICIAL_DOCUMENTS]},
    }


def candidate(work_id: str, owner: str, commit_sha: str | None) -> dict:
    work = workbench.get_record(work_id, owner)
    config, indexes, can_build = None, [], False
    try:
        cfg = _compile_work(work)
    except (KeyError, TypeError, ValueError):
        issues = [{"code": "pipeline", "message": "저장된 단계 설정을 제출 파이프라인으로 만들 수 없습니다."}]
    else:
        config = cfg.model_dump(mode="json")
        issues = _config_issues(cfg)
        if not issues:
            indexes = _ready_indexes(cfg)
            if not indexes:
                issues.append({"code": "index", "message": "공식 설명서 두 개로 만든 호환 공유 색인이 필요합니다."})
                try:
                    _official_pdf_paths()
                except ValueError as exc:
                    issues.append({"code": "index_build", "message": str(exc)})
                else:
                    can_build = True
    try:
        _ready_to_activate(commit_sha)
    except ValueError as exc:
        issues.append({"code": "deployment", "message": str(exc)})
    return {**_fields(work, _CANDIDATE_COLUMNS), "source_files": work_source_files(work),
            "config": config, "eligible": bool(indexes) and not issues,
            "issues": issues, "indexes": indexes, "can_build_index": can_build,
            "index_job": _index_job(owner, work_id, work["revision"])}


def queue_official_index(work_id: str, revision: int, owner: str, openai_api_key: str | None) -> dict:
    from app.workers.worker import enqueue

    with db.transaction():
        work = workbench.get_record(work_id, owner)
        workbench.check_revision(work, revision)
        cfg = _compile_work(work)
        _require_config(cfg)
        if _ready_indexes(cfg):
            raise Conflict("이 설정에 맞는 공식 공유 색인이 이미 있습니다.")
        existing = _index_job(owner, work_id, revision)
        if existing and existing["status"] in ("queued", "running"):
            return {"job_id": existing["job_id"]}
        _require_index_credentials(openai_api_key)
        _official_pdf_paths()
        job_id = enqueue(INDEX_JOB, {"work_id": work_id, "revision": revision, "config_yaml": cfg.to_yaml()}, owner)
        if sealed := credentials.seal(openai_api_key):
            db.get_conn().execute("INSERT INTO submission_index_job_credentials VALUES (?, ?)", (job_id, sealed))
    return {"job_id": job_id}


def index_job_key(job_id: str) -> str | None:
    row = db.get_conn().execute("SELECT credential FROM submission_index_job_credentials WHERE job_id=?", (job_id,)).fetchone()
    return credentials.unseal(row["credential"]) if row else None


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
            if hashlib.sha256(data).hexdigest() != _BY_FILE[path.name].sha256:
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
    with db.transaction() as conn:
        if active_submission():
            raise Conflict("이미 평가용 제출이 잠겨 있습니다. 평가 종료 후 새로 활성화하세요.")
        work = workbench.get_record(work_id, owner)
        workbench.check_revision(work, revision)
        cfg = _compile_work(work)
        _require_config(cfg)
        row = get_index_row(index_version)
        if row is None or not _matching_index(cfg, row):
            raise ValueError("선택한 색인이 공식 문서 또는 저장된 단계 설정과 일치하지 않습니다.")
        submission_id = new_id("sub")
        conn.execute(
            "INSERT INTO agent_submissions (submission_id, work_id, work_name, revision, index_version, commit_sha, "
            "config_hash, config, endpoint, activated_at, activated_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (submission_id, work_id, work["name"], revision, index_version, commit_sha, cfg.config_hash(),
             db.dumps(cfg), endpoint, utcnow().isoformat(), owner),
        )
        return _public_snapshot(active_submission(), owner)


def finish(submission_id: str, owner: str) -> dict:
    with db.transaction() as conn:
        active = active_submission()
        if active is None or active["submission_id"] != submission_id:
            raise Conflict("현재 활성 제출이 아닙니다.")
        if active["activated_by"] != owner:
            raise PermissionError("활성화한 계정만 Portal 평가를 종료할 수 있습니다.")
        finished_at = utcnow().isoformat()
        conn.execute("UPDATE agent_submissions SET finished_at=?, finished_by=? WHERE submission_id=?",
                     (finished_at, owner, submission_id))
        return _public_snapshot({**active, "finished_at": finished_at, "finished_by": owner}, owner)
