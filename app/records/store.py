"""Server-side record index.

Records live in the team git repository under records/<record_id>/. `sync()` fetches every remote branch
into the server's mirror, verifies each new record against its record.json (SHA-256 per file; an LFS pointer's
oid is the content hash) and adds one row per record. File contents are read from git on demand and cached
content-addressed under <artifact_dir>/record_store/blobs/. Server reproductions (source="server") are stored
only in that cache.
"""
from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, case, func, select, update
from sqlalchemy.exc import NoResultFound

from app.config import get_settings
from app.errors import Conflict
from app.observability.tracer import new_id
from app.records import compare as comparing
from app.records import gitrepo
from app.records.files import iter_jsonl, read_jsonl_page, verify
from app.records.schema import MANIFEST, TEXT_SUFFIXES, Manifest
from app.schemas.models import utcnow
from app.storage import db
from app.storage.models import ExperimentRecord, ExperimentRecordFile, RecordReproduction, RecordSync

LIST_LIMIT = 200
ROW_LIMIT = 200


def store_dir() -> Path:
    path = get_settings().artifact_dir / "record_store"
    (path / "blobs").mkdir(parents=True, exist_ok=True)
    (path / "staging").mkdir(parents=True, exist_ok=True)
    return path


def blob_path(sha256: str) -> Path:
    return store_dir() / "blobs" / sha256[:2] / sha256


def _cache(sha256: str, data: bytes) -> Path:
    target = blob_path(sha256)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f"{target.name}.{os.getpid()}.part")
        from app.config import ROOT
        linked = False
        for object_root in (ROOT / '.git/lfs/objects', store_dir() / 'repo.git/lfs/objects'):
            existing = object_root / sha256[:2] / sha256[2:4] / sha256
            if existing.is_file() and existing.stat().st_size == len(data):
                try:
                    os.link(existing, temporary)
                    linked = True
                    break
                except OSError:
                    pass
        if not linked:
            temporary.write_bytes(data)
        os.replace(temporary, target)
    return target


# ---- sync from git ---------------------------------------------------------------------------------------------

def _verify_tree(repo: Path, record_id: str, tree: dict[str, gitrepo.TreeFile]) -> tuple[Manifest, dict[str, dict]]:
    """Check one records/<id>/ directory against its record.json. Returns the manifest and file rows."""
    if MANIFEST not in tree:
        raise ValueError("record.json 이 없습니다.")
    manifest = Manifest.model_validate_json(gitrepo.read_blob(repo, tree[MANIFEST].blob))
    if manifest.record_id != record_id:
        raise ValueError(f"디렉터리 이름과 record_id 가 다릅니다 ({manifest.record_id}).")
    present = set(tree) - {MANIFEST}
    if missing := sorted(set(manifest.files) - present):
        raise ValueError("커밋에 없는 파일: " + ", ".join(missing[:5]))
    if extra := sorted(present - set(manifest.files)):
        raise ValueError("record.json 에 없는 파일: " + ", ".join(extra[:5]))
    rows: dict[str, dict] = {}
    paths = sorted(manifest.files)
    for path, (_, data) in zip(paths, gitrepo.iter_blobs(repo, [tree[p].blob for p in paths])):
        entry = manifest.files[path]
        pointer = gitrepo.lfs_pointer(data) if len(data) < 512 else None
        if pointer:
            sha, size = pointer
        else:
            import hashlib
            sha, size = hashlib.sha256(data).hexdigest(), len(data)
        if sha != entry.sha256 or size != entry.bytes:
            raise ValueError(f"내용이 record.json 과 다릅니다: {path}")
        rows[path] = {"sha256": sha, "bytes": size, "rows": entry.rows, "git_blob": tree[path].blob, "lfs": int(bool(pointer))}
    return manifest, rows


def _insert(manifest: Manifest, owner: str, files: dict[str, dict], *, source: str, git_commit: str | None = None,
            manifest_blob: str | None = None, branches: list[str] | None = None,
            reproduction_of: str | None = None) -> None:
    with db.transaction():
        db.add(ExperimentRecord(
            record_id=manifest.record_id, owner=owner, title=manifest.title, kind=manifest.kind,
            agent_tool="", created_at=manifest.created_at.isoformat(), uploaded_at=utcnow().isoformat(),
            parent=manifest.parent, commit_sha=manifest.code.commit, dirty=int(manifest.code.dirty),
            config_hash=manifest.config_hash, dataset_name=manifest.dataset.name if manifest.dataset else None,
            dataset_version=manifest.dataset.version if manifest.dataset else None, metrics=manifest.metrics,
            manifest=manifest.dump(), reproduction="reproduction" if reproduction_of else "shared",
            reproduction_of=reproduction_of, source=source, git_commit=git_commit, manifest_blob=manifest_blob,
            branches=branches))
        for path, row in files.items():
            db.add(ExperimentRecordFile(record_id=manifest.record_id, path=path, **row))


def _publication_blob(repo: Path, heads: dict[str, str], publication: dict) -> str:
    """An authenticated sync hint proves a reachable origin commit, never who pushed it."""
    import re
    branch, commit, rid = (publication.get(key, '') for key in ('branch', 'commit', 'record_id'))
    if (branch not in heads or not re.fullmatch(r'[0-9a-f]{40}', commit)
            or not gitrepo.has_commit(repo, commit)
            or gitrepo.run(['merge-base', '--is-ancestor', commit, heads[branch]], repo, check=False).returncode):
        raise Conflict('공유한 커밋이 원격 브랜치의 이력에 없습니다. Git push 상태를 확인하세요.')
    from app.replays.store import is_replay
    path = f'experiment-data/replay/{rid}.replay.json' if is_replay(rid) else f'records/{rid}/{MANIFEST}'
    entries = gitrepo.run(['ls-tree', '-z', commit, '--', path], repo).stdout.decode().split('\0')
    for entry in filter(None, entries):
        metadata, actual_path = entry.split('\t', 1)
        mode, kind, blob = metadata.split()
        if actual_path == path and kind == 'blob' and mode != '120000':
            return blob
    raise Conflict('공유한 원격 커밋에서 기록 파일을 확인하지 못했습니다.')


def sync(requested_by: str | None = None, *, publication: dict | None = None) -> dict[str, Any]:
    """Fetch all remote branches and index records not seen before. Safe to call repeatedly."""
    with db.operation_lock("records", "sync") as acquired:
        if not acquired:
            raise Conflict("다른 동기화가 진행 중입니다. 잠시 후 다시 시도하세요.")
        sync_id = new_id("sync")
        db.add(RecordSync(sync_id=sync_id, started_at=utcnow().isoformat(), requested_by=requested_by))
        added, problems = [], []
        try:
            repo = gitrepo.fetch()
            heads = gitrepo.branches(repo)
            published_blob = _publication_blob(repo, heads, publication) if publication else None
            known = {r["record_id"]: r for r in db.rows(select(ExperimentRecord.record_id, ExperimentRecord.manifest_blob,
                                                                ExperimentRecord.branches)
                                                         .where(ExperimentRecord.source == "git"))}
            seen: dict[str, set[str]] = {}
            for branch, head in sorted(heads.items()):
                for record_id, tree in gitrepo.record_trees(repo, head).items():
                    blob = tree.get(MANIFEST).blob if MANIFEST in tree else None
                    if record_id in known:
                        if blob and known[record_id]["manifest_blob"] != blob:
                            problems.append({"record_id": record_id, "branch": branch,
                                             "problem": "같은 record_id 에 다른 record.json 이 있습니다. 기록은 고치지 말고 새로 만드세요."})
                        else:
                            seen.setdefault(record_id, set()).add(branch)
                        continue
                    try:
                        manifest, files = _verify_tree(repo, record_id, tree)
                    except ValueError as exc:
                        problems.append({"record_id": record_id, "branch": branch, "problem": str(exc)})
                        continue
                    email, commit = gitrepo.first_author(repo, head, f"records/{record_id}/{MANIFEST}")
                    gitrepo.keep(repo, record_id, commit or head)
                    _insert(manifest, email or manifest.author, files, source="git", git_commit=commit or head,
                            manifest_blob=blob, branches=[branch])
                    known[record_id] = {"record_id": record_id, "manifest_blob": blob, "branches": [branch]}
                    seen.setdefault(record_id, set()).add(branch)
                    added.append(record_id)
            from app.replays.store import sync_git
            replays = sync_git(repo, heads)
            added.extend(replays['added'])
            problems.extend(replays['problems'])
            for rid, names in replays['seen'].items():
                seen.setdefault(rid, set()).update(names)
            with db.transaction():
                if publication:
                    rid = publication["record_id"]
                    if publication["branch"] not in seen.get(rid, set()):
                        raise Conflict("공유한 커밋에서 기록을 확인하지 못했습니다.")
                    current = db.row(select(ExperimentRecord.manifest_blob).where(ExperimentRecord.record_id == rid))
                    if current is None or current['manifest_blob'] != published_blob:
                        raise Conflict('공유한 커밋의 기록 내용과 서버가 확인한 기록이 다릅니다.')
                    # A requester is not evidence of the Git pusher. Preserve any
                    # prior attribution and the first confirmed publication.
                    db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id == rid,
                        ExperimentRecord.shared_commit.is_(None)).values(
                            shared_at=utcnow().isoformat(), shared_commit=publication["commit"]))
                for record_id, names in seen.items():
                    db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id == record_id)
                               .values(branches=sorted(names)))
                db.execute(update(RecordSync).where(RecordSync.sync_id == sync_id).values(
                    finished_at=utcnow().isoformat(), added=len(added), branches=len(heads), problems=problems))
            from app.records import pushers
            push_status = pushers.refresh(repo, heads)
            return {"sync_id": sync_id, "added": added, "branches": len(heads), "records": len(known),
                    "problems": problems, "push_attribution":push_status}
        except Exception as exc:
            db.execute(update(RecordSync).where(RecordSync.sync_id == sync_id).values(
                finished_at=utcnow().isoformat(), error=f"{type(exc).__name__}: {exc}"[:2000]))
            if isinstance(exc, gitrepo.GitError):
                raise Conflict(f"저장소를 읽지 못했습니다: {exc}") from exc
            raise


def last_sync() -> dict[str, Any] | None:
    return db.row(select(RecordSync).order_by(RecordSync.started_at.desc()))


# ---- server-made records (reproductions) ------------------------------------------------------------------------

def ingest_directory(directory: Path, owner: str, *, reproduction_of: str | None = None) -> Manifest:
    manifest = verify(directory)
    files = {}
    for path, entry in manifest.files.items():
        target = blob_path(entry.sha256)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f"{target.name}.{os.getpid()}.part")
            shutil.copyfile(directory / path, temporary)
            os.replace(temporary, target)
        files[path] = {"sha256": entry.sha256, "bytes": entry.bytes, "rows": entry.rows, "git_blob": None, "lfs": 0}
    _insert(manifest, owner, files, source="server", reproduction_of=reproduction_of)
    return manifest


# ---- reading ----------------------------------------------------------------------------------------------------

def attribution(record: dict, evidence: dict | None = None) -> dict:
    """Only a matching provider event establishes an authenticated pusher."""
    return {'git_author':record.get('owner'), 'git_commit':record.get('git_commit'),
        'pusher':evidence['actor'] if evidence else None, 'pusher_verified':bool(evidence),
        'provider':evidence['provider'] if evidence else None, 'push_evidence':evidence,
        'sharing_confirmed_by':record.get('shared_by')}


LIST_COLUMNS = (ExperimentRecord.record_id, ExperimentRecord.owner, ExperimentRecord.title, ExperimentRecord.kind,
                ExperimentRecord.created_at, ExperimentRecord.uploaded_at,
                ExperimentRecord.parent, ExperimentRecord.commit_sha, ExperimentRecord.git_commit, ExperimentRecord.dirty,
                ExperimentRecord.config_hash, ExperimentRecord.dataset_name, ExperimentRecord.dataset_version,
                ExperimentRecord.metrics, ExperimentRecord.reproduction, ExperimentRecord.reproduction_of,
                ExperimentRecord.pinned_at, ExperimentRecord.pinned_by, ExperimentRecord.branches,
                ExperimentRecord.source, ExperimentRecord.shared_by, ExperimentRecord.shared_at,
                ExperimentRecord.shared_commit, ExperimentRecord.manifest["source"].label("origin"),
                ExperimentRecord.manifest["dataset"]["cases"].as_integer().label("cases"))


def list_records(*, dataset: str | None = None, owner: str | None = None, agent: str | None = None,
                 reproduction: str | None = None, pinned: bool | None = None, query: str = "",
                 branch: str | None = None, include_reproductions: bool = False, limit: int = 50,
                 offset: int = 0, category: str | None = None, sort: str = "recent", scope: str = "all",
                 compact: bool = False) -> dict[str, Any]:
    columns = LIST_COLUMNS
    if compact:
        origin = func.json_object('kind', ExperimentRecord.manifest['source']['kind'].as_string(),
                                  'dataset', ExperimentRecord.manifest['source']['dataset'].as_string(),
                                  type_=JSON).label('origin')
        metric_names=('hit@5','context_evidence_complete_rate','n_cases','n_questions','latency_p50_ms','cost_avg_usd')
        fields=[part for name in metric_names for part in (name,ExperimentRecord.metrics[name].as_float())]
        metrics=func.json_object(*fields,type_=JSON).label('metrics')
        columns = tuple(column for column in LIST_COLUMNS if column.key not in {'origin','metrics'}) + (origin,metrics)
    statement = select(*columns)
    # Once migrated, normal navigation shows replay references. Legacy records remain addressable.
    modern = db.scalar(select(ExperimentRecord.record_id).where(func.length(ExperimentRecord.record_id) == 64).limit(1))
    if modern and scope != 'legacy':
        statement = statement.where(func.length(ExperimentRecord.record_id) == 64,
                                    (ExperimentRecord.branches != []) | (ExperimentRecord.source == "server"))
    elif scope == 'legacy':
        statement = statement.where(func.length(ExperimentRecord.record_id) != 64)
    if dataset:
        statement = statement.where(ExperimentRecord.dataset_name == dataset)
    if owner:
        statement = statement.where(ExperimentRecord.owner == owner)
    if agent:
        statement = statement.where(ExperimentRecord.agent_tool == agent)
    if reproduction:
        statement = statement.where(ExperimentRecord.reproduction == reproduction)
    if pinned is not None:
        statement = statement.where(ExperimentRecord.pinned_at.is_not(None) if pinned else ExperimentRecord.pinned_at.is_(None))
    if not include_reproductions:
        statement = statement.where(ExperimentRecord.reproduction_of.is_(None))
    if query:
        like = f"%{query}%"
        statement = statement.where(ExperimentRecord.title.like(like) | ExperimentRecord.record_id.like(like))
    if scope == "experiments":
        statement = statement.where((ExperimentRecord.kind == "evaluation") |
                                    (ExperimentRecord.manifest["source"]["kind"].as_string() == "web_experiment_published"))
    if category == "evaluation":
        statement = statement.where(ExperimentRecord.kind == "evaluation")
    elif category:
        statement = statement.where(ExperimentRecord.manifest["source"]["kind"].as_string() == category)
    ordering = [ExperimentRecord.created_at.desc(), ExperimentRecord.record_id.desc()]
    if sort != 'recent':
        numeric = func.json_type(ExperimentRecord.metrics, '$.' + json.dumps(sort)).in_(('integer','real'))
        value = case((numeric, ExperimentRecord.metrics[sort].as_float()), else_=None)
        ordering.insert(0, (value.asc() if sort in {'latency_p50_ms','cost_avg_usd'} else value.desc()).nulls_last())
    if not branch:
        # One SQL snapshot supplies the exact count and only the visible page, with a stable tie breaker.
        visible = db.rows(statement.add_columns(func.count().over().label('_total')).order_by(*ordering)
                          .offset(offset).limit(min(limit, LIST_LIMIT)))
        total = visible[0]['_total'] if visible else db.scalar(select(func.count()).select_from(statement.subquery()))
        for row in visible:
            row.pop('_total',None)
    else:
        # Branch names are stored as JSON arrays. Preserve the compatibility filter for this small catalog.
        rows = [row for row in db.rows(statement.order_by(*ordering)) if branch in (row['branches'] or [])]
        total, visible = len(rows), rows[offset:offset + min(limit, LIST_LIMIT)]
    from app.records import pushers
    evidence = pushers.for_records([record['record_id'] for record in visible])
    for record in visible:
        record['attribution'] = attribution(record, evidence.get(record['record_id']))
    return {"total": total, "offset": offset, "limit": min(limit,LIST_LIMIT), "records": visible, "last_sync": last_sync()}


def summary() -> dict[str, Any]:
    """Counts for the home flow: shared → reproduced → pinned."""
    modern = db.scalar(select(ExperimentRecord.record_id).where(func.length(ExperimentRecord.record_id) == 64).limit(1))
    base = select(ExperimentRecord.reproduction, func.count().label("n")).where(ExperimentRecord.reproduction_of.is_(None))
    if modern:
        base = base.where(func.length(ExperimentRecord.record_id) == 64, ExperimentRecord.branches != [])
    states = {r["reproduction"]: r["n"] for r in db.rows(base.group_by(ExperimentRecord.reproduction))}
    pinned = db.scalar(select(func.count()).select_from(ExperimentRecord).where(ExperimentRecord.pinned_at.is_not(None)))
    category = ExperimentRecord.manifest["source"]["kind"].as_string()
    cat_query = select(category.label("category"), func.count().label("n")).where(ExperimentRecord.reproduction_of.is_(None))
    if modern:
        cat_query = cat_query.where(func.length(ExperimentRecord.record_id) == 64, ExperimentRecord.branches != [])
    categories = {r["category"] or "attachment": r["n"] for r in db.rows(cat_query.group_by(category))}
    return {"records": sum(states.values()), "states": states, "pinned": pinned,
            "categories": categories,
            "experiments": sum(categories.get(k, 0) for k in ("web_experiment", "server_experiment", "web_experiment_published")),
            "last_sync": last_sync()}


def datasets() -> list[dict[str, Any]]:
    return db.rows(select(ExperimentRecord.dataset_name, func.count().label("records"))
                   .where(ExperimentRecord.dataset_name.is_not(None), ExperimentRecord.reproduction_of.is_(None))
                   .group_by(ExperimentRecord.dataset_name).order_by(func.count().desc()))


def settle_stale(record_id: str) -> None:
    """A reproduction whose job ended without reporting back (worker killed, job cancelled before start)."""
    from app.storage.models import Job
    from app.storage.status import ACTIVE
    stale = db.rows(select(RecordReproduction.reproduction_id, Job.status.label("job_status"))
                    .join(Job, Job.job_id == RecordReproduction.job_id)
                    .where(RecordReproduction.record_id == record_id,
                           RecordReproduction.status.in_(("queued", "running")), Job.status.not_in(ACTIVE)))
    if not stale:
        return
    with db.transaction():
        for row in stale:
            status = "cancelled" if row["job_status"] == "cancelled" else "failed"
            db.execute(update(RecordReproduction).where(RecordReproduction.reproduction_id == row["reproduction_id"],
                                                        RecordReproduction.status.in_(("queued", "running")))
                       .values(status=status, finished_at=utcnow().isoformat(),
                               error="재현 작업이 결과를 남기지 못하고 끝났습니다."))
        last = db.row(select(RecordReproduction.status).where(
            RecordReproduction.record_id == record_id,
            RecordReproduction.status.in_(("reproduced", "diverged", "failed", "queued", "running")))
            .order_by(RecordReproduction.requested_at.desc()))
        state = {"queued": "reproducing", "running": "reproducing"}.get(last["status"], last["status"]) if last else "shared"
        if db.scalar(select(RecordReproduction.reproduction_id).where(
                RecordReproduction.record_id == record_id,
                RecordReproduction.status.in_(("queued", "running"))).limit(1)):
            state = "reproducing"
        db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id == record_id).values(reproduction=state))


def get_record(record_id: str) -> dict[str, Any]:
    settle_stale(record_id)
    record = db.row(select(ExperimentRecord).where(ExperimentRecord.record_id == record_id))
    if record is None:
        raise NoResultFound("실험 기록을 찾을 수 없습니다.")
    record["children"] = db.rows(select(ExperimentRecord.record_id, ExperimentRecord.title, ExperimentRecord.reproduction)
                                 .where(ExperimentRecord.parent == record_id).order_by(ExperimentRecord.created_at))
    record["reproductions"] = db.rows(select(RecordReproduction).where(RecordReproduction.record_id == record_id)
                                      .order_by(RecordReproduction.requested_at.desc()))
    from app.records import pushers
    record['attribution'] = attribution(record, pushers.for_records([record_id]).get(record_id))
    return record


def file_entry(record_id: str, path: str) -> dict[str, Any]:
    entry = db.row(select(ExperimentRecordFile).where(ExperimentRecordFile.record_id == record_id,
                                                      ExperimentRecordFile.path == path))
    if entry is None:
        raise NoResultFound("기록에 그 파일이 없습니다.")
    return entry


def file_path(record_id: str, path: str) -> Path:
    """Local path of the file's content, read from git (and Git LFS) into the cache on first use."""
    entry = file_entry(record_id, path)
    target = blob_path(entry["sha256"])
    if target.exists():
        return target
    if not entry["git_blob"]:
        raise NoResultFound("저장된 파일 내용이 없습니다.")
    repo = gitrepo.mirror()
    data = gitrepo.read_blob(repo, entry["git_blob"])
    if entry["lfs"]:
        try:
            from app.replays.store import is_replay, graph, asset_bytes
            if is_replay(record_id):
                ref = graph(get_record(record_id))['files'][path]
                data = asset_bytes(repo, record_id, ref, entry['git_blob'])
            else:
                data = gitrepo.lfs_content(repo, record_id, path, data)
        except gitrepo.GitError as exc:
            raise Conflict(str(exc)) from exc
    import hashlib
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise Conflict(f"git 에서 읽은 내용이 기록과 다릅니다: {path}")
    return _cache(entry["sha256"], data)


@lru_cache(maxsize=4)
def read_blob_json(path: str) -> Any:
    with Path(path).open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def read_json(record: dict, name: str, default: Any = None) -> Any:
    if name not in record["manifest"]["files"]:
        return default
    path = file_path(record["record_id"], name)
    return read_blob_json(str(path))


def iter_rows(record: dict, name: str) -> Iterator[dict]:
    if name in record["manifest"]["files"]:
        yield from iter_jsonl(file_path(record["record_id"], name))


def read_rows(record_id: str, path: str, offset: int = 0, limit: int = 50) -> dict[str, Any]:
    entry = file_entry(record_id, path)
    if not path.endswith(".jsonl"):
        raise ValueError("행 단위 조회는 JSONL 파일만 지원합니다.")
    return {"path": path, "rows": entry["rows"], "offset": offset,
            "items": read_jsonl_page(file_path(record_id, path), offset, min(limit, ROW_LIMIT))}


def read_text(record_id: str, path: str, max_bytes: int = 2 * 1024 * 1024) -> dict[str, Any]:
    if not path.endswith(TEXT_SUFFIXES):
        raise ValueError("텍스트 파일이 아닙니다.")
    blob = file_path(record_id, path)
    with blob.open("rb") as stream:
        data = stream.read(max_bytes + 1)
    return {"path": path, "bytes": blob.stat().st_size, "truncated": len(data) > max_bytes,
            "text": data[:max_bytes].decode("utf-8", "replace")}


def all_rows(record_id: str, path: str) -> list[dict[str, Any]]:
    try:
        blob = file_path(record_id, path)
    except NoResultFound:
        return []
    return list(iter_jsonl(blob))


def vector_rows(record_id: str, path: str, offset: int = 0, limit: int = 20) -> dict[str, Any]:
    import numpy as np
    if not path.endswith(".npy"):
        raise ValueError("NumPy 배열 파일만 조회할 수 있습니다.")
    array = np.load(file_path(record_id, path), mmap_mode="r", allow_pickle=False)
    if array.ndim != 2:
        raise ValueError("행·열로 이루어진 벡터 배열만 조회할 수 있습니다.")
    metadata = []
    record = get_record(record_id)
    if path == 'index/vectors.npy' and 'index/vector_manifest.jsonl' in record['manifest']['files']:
        mapping = all_rows(record_id, 'index/vector_manifest.jsonl')
        representations = {(r.get('index'),r.get('chunk_id')):r.get('text') for r in all_rows(record_id,'index/repr.jsonl')}
        chunks = {r.get('chunk_id'):r for r in all_rows(record_id,'index/chunks.jsonl')}
        by_row = {r.get('vector_row'):r for r in mapping}
        for n in range(offset,min(offset+min(limit,20),array.shape[0])):
            row=by_row.get(n,{})
            chunk=chunks.get(row.get('chunk_id'),{})
            key=(row.get('index'),row.get('chunk_id'))
            metadata.append({**chunk,**row,'vector_row':n,
                'embedding_text':representations[key] if key in representations else row.get('search_text',chunk.get('text'))})
    return {"path": path, "shape": list(array.shape), "dtype": str(array.dtype), "rows": array.shape[0],
            "offset": offset, "items": array[offset:offset + min(limit, 20)].tolist(), 'metadata':metadata}


def config_text(record_id: str) -> str | None:
    try:
        return file_path(record_id, "config.yaml").read_text(encoding="utf-8")
    except NoResultFound:
        return None


def compare(a: str, b: str, *, offset: int = 0, limit: int | None = None, query: str = '', summary_only: bool = False, questions_only: bool = False,
            include_judgements: bool = False, answer_transition: str = '') -> dict[str, Any]:
    ra, rb = get_record(a), get_record(b)
    keys = ("record_id", "title", "owner", "dataset_name", "config_hash", "commit_sha")
    from app.replays.store import graph
    qa, qb = (graph(ra) or {}).get('question'), (graph(rb) or {}).get('question')
    same_dataset = qa['id'] == qb['id'] if qa and qb else ra['dataset_version'] == rb['dataset_version']
    def results_path(record):
        try:return str(file_path(record['record_id'],'results.jsonl'))
        except NoResultFound:return None
    snapshot=comparing.file_question_changes(results_path(ra),results_path(rb),include_judgements or bool(answer_transition))
    changes=snapshot['changes']
    if answer_transition:
        changes = [row for row in changes if row.get('answer_transition') == answer_transition]
    if query:
        lowered=query.casefold()
        changes=[row for row in changes if lowered in (row['question_id']+' '+(row.get('question') or '')).casefold()]
    selected=[] if summary_only else changes[offset:offset+limit] if limit is not None else changes[offset:]
    questions={**snapshot,'changes':selected,'total':len(changes),'all_changes':snapshot['total'],
               'offset':offset,'limit':limit,'truncated':False}
    if questions_only:
        return {'a':{'record_id':a},'b':{'record_id':b},'questions':questions}
    from app.records.report_views import paired_material
    def side(record):
        manifest = record.get("manifest", {})
        return {**{k: record[k] for k in keys}, "kind": manifest.get("kind"),
                "category": manifest.get("source", {}).get("kind"),
                "paired_material": paired_material(record) if not snapshot["common"] else None,
                "has_reports": any(p.startswith("files/") for p in manifest.get("files", {}))}
    settings_a,settings_b=config_text(a),config_text(b)
    return {"a": side(ra), "b": side(rb),
            "same_dataset": same_dataset,
            "dataset_comparison":('same' if same_dataset else 'different') if ((qa and qb) or (ra['dataset_version'] and rb['dataset_version'])) else 'unknown',
            "config": comparing.config_diff(settings_a,settings_b),
            "config_available":{"a":bool(settings_a and settings_a.strip()),"b":bool(settings_b and settings_b.strip())},
            "metrics": comparing.metric_deltas(ra["metrics"] or {}, rb["metrics"] or {}),
            "questions":questions}


# ---- pin ----------------------------------------------------------------------------------------------------------

def pin(record_id: str, actor: str, reason: str = "") -> dict[str, Any]:
    with db.transaction():
        record = get_record(record_id)
        if record["kind"] != "evaluation" or record["reproduction_of"]:
            raise Conflict("평가 기록만 고정할 수 있습니다.")
        if record["pinned_at"]:
            return {"record_id": record_id, "pinned_at": record["pinned_at"]}
        if record["reproduction"] != "reproduced" and not reason.strip():
            raise Conflict("재현되지 않은 기록을 고정하려면 사유를 남겨 주세요.")
        from app.replays.store import graph
        if graph(record) and graph(record).get('vector'):
            from app.replays.cache import cache_key, pin as pin_cache
            pin_cache(cache_key(record), 'candidate', record_id)
        now = utcnow().isoformat()
        db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id == record_id)
                   .values(pinned_at=now, pinned_by=actor, pin_reason=reason.strip() or None))
    return {"record_id": record_id, "pinned_at": now}


def unpin(record_id: str, actor: str) -> dict[str, Any]:
    with db.transaction():
        get_record(record_id)
        from sqlalchemy import delete
        from app.storage.models import VectorCachePin
        db.execute(delete(VectorCachePin).where(VectorCachePin.kind == 'candidate', VectorCachePin.reference_id == record_id))
        db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id == record_id)
                   .values(pinned_at=None, pinned_by=None, pin_reason=None))
    return {"record_id": record_id, "pinned_at": None}
