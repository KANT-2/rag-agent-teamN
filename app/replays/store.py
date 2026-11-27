"""Git-backed replay catalog, projected onto the existing result/reproduction API.

Only committed objects are indexed. The worktree is never used to serve evidence.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import yaml
from sqlalchemy import select
from app.records import gitrepo
from app.replays.assets import Ref, ID
from app.replays.export import references
from app.storage import db
from app.storage.models import ExperimentRecord


def is_replay(value: str) -> bool:
    import re
    return bool(re.fullmatch(ID, value))


def asset_bytes(repo: Path, replay_id: str, ref: dict, blob: str) -> bytes:
    parsed = Ref.model_validate(ref)
    data = gitrepo.read_blob(repo, blob)
    if gitrepo.lfs_pointer(data):
        from app.config import ROOT
        for object_root in (repo / 'lfs/objects', ROOT / '.git/lfs/objects'):
            cached = object_root / parsed.id[:2] / parsed.id[2:4] / parsed.id
            if cached.is_file() and cached.stat().st_size == parsed.bytes:
                data = cached.read_bytes()
                break
    if gitrepo.lfs_pointer(data):
        gitrepo.run(['lfs', 'fetch', gitrepo.lfs_remote(), f'refs/records/{replay_id}', '--include', parsed.path], repo, timeout=1800)
        data = gitrepo.run(['lfs', 'smudge', parsed.path], repo, input=data, smudge=True).stdout
    if len(data) != parsed.bytes or hashlib.sha256(data).hexdigest() != parsed.id:
        raise ValueError(f'공유 자산의 내용이 ID와 다릅니다: {parsed.path}')
    return data


def sync_git(repo: Path, heads: dict[str, str]) -> dict:
    from app.records import store
    from app.records.schema import Manifest
    known = {r['record_id'] for r in db.rows(select(ExperimentRecord.record_id))}
    added, problems, seen = [], [], {}
    blob_info = {}
    def read(blob):
        if blob not in blob_info:
            blob_info[blob] = gitrepo.read_blob(repo, blob)
        return blob_info[blob]
    for branch, head in sorted(heads.items()):
        entries = gitrepo.run(['ls-tree', '-r', '-z', head, '--', 'experiment-data/'], repo).stdout.decode()
        tree = {}
        for entry in filter(None, entries.split('\0')):
            meta, path = entry.split('\t', 1)
            mode, kind, blob = meta.split()
            if kind == 'blob' and mode != '120000':
                tree[path] = blob
        fetched_manifests = False
        for path, blob in tree.items():
            replay_id = Path(path).name.removesuffix('.replay.json')
            if not path.startswith('experiment-data/replay/') or not path.endswith('.replay.json') or not is_replay(replay_id):
                continue
            if replay_id in known:
                seen.setdefault(replay_id, set()).add(branch)
                continue
            raw = read(blob)
            if gitrepo.lfs_pointer(raw):
                if not fetched_manifests:
                    gitrepo.run(['lfs', 'fetch', gitrepo.lfs_remote(), head, '--include', 'experiment-data/replay/*.replay.json'], repo, timeout=1800)
                    fetched_manifests = True
                raw = gitrepo.run(['lfs', 'smudge', path], repo, input=raw, smudge=True).stdout
            if len(raw) > 4 * 1024 * 1024:
                continue
            try:
                replay = json.loads(raw)
                if not isinstance(replay, dict) or replay.get('schema') != 'brother-lab/replay@1':
                    continue
                if hashlib.sha256(raw).hexdigest() != replay_id:
                    raise ValueError('replay ID와 내용의 SHA-256이 다릅니다.')
                refs = references(replay)
                for ref in refs:
                    parsed = Ref.model_validate(ref)
                    asset_blob = tree.get(parsed.path)
                    if not asset_blob:
                        raise ValueError(f'커밋에 없는 자산: {parsed.path}')
                    data = read(asset_blob)
                    pointer = gitrepo.lfs_pointer(data)
                    sha, size = pointer or (hashlib.sha256(data).hexdigest(), len(data))
                    if (sha, size) != (parsed.id, parsed.bytes):
                        raise ValueError(f'자산 ID 불일치: {parsed.path}')
                email, commit = gitrepo.first_author(repo, head, path)
                gitrepo.keep(repo, replay_id, commit or head)
                files, rows = {}, {}
                for name, ref in replay['files'].items():
                    parsed = Ref.model_validate(ref)
                    entry = {'sha256': parsed.id, 'bytes': parsed.bytes, 'rows': parsed.rows}
                    file_blob = tree[parsed.path]
                    lfs = bool(gitrepo.lfs_pointer(read(file_blob)))
                    if name == 'config.yaml' and parsed.ext == 'json':
                        config = json.loads(asset_bytes(repo, replay_id, ref, file_blob))
                        data = yaml.safe_dump(config, allow_unicode=True, sort_keys=False).encode()
                        entry = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data), 'rows': None}
                        store._cache(entry['sha256'], data)
                        file_blob, lfs = None, False
                    files[name] = entry
                    rows[name] = {**entry, 'git_blob': file_blob, 'lfs': int(lfs)}
                metadata = replay['metadata']
                source = {**metadata.get('source', {}), 'replay': replay}
                manifest = Manifest.model_validate({**metadata, 'schema': 'brother-lab/record@1',
                    'record_id': replay_id, 'parent': replay.get('parent'), 'source': source, 'files': files})
                store._insert(manifest, email or manifest.author, rows, source='git', git_commit=commit or head,
                              manifest_blob=blob, branches=[branch])
                known.add(replay_id)
                seen.setdefault(replay_id, set()).add(branch)
                added.append(replay_id)
            except (ValueError, KeyError, TypeError) as exc:
                problems.append({'record_id': replay_id, 'branch': branch, 'problem': str(exc)[:1000]})
    from sqlalchemy import update
    for rid in known:
        if is_replay(rid) and rid not in seen:
            db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id == rid).values(branches=[]))
    return {'added': added, 'problems': problems, 'seen': seen}


def graph(record: dict) -> dict | None:
    return (record.get('manifest', {}).get('source') or {}).get('replay')


def ingest_local(root: Path, replay_id: str, owner: str, *, reproduction_of: str | None = None):
    """Keep a private server reproduction in the content cache, without publishing it to Git."""
    from app.records import store
    from app.records.schema import Manifest
    from app.replays.assets import verify
    import os
    path = root / 'experiment-data/replay' / (replay_id + '.replay.json')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != replay_id:
        raise ValueError('replay SHA-256 불일치')
    replay = json.loads(raw)
    for ref in references(replay):
        source = verify(root, ref)
        target = store.blob_path(ref['id'])
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, target)
            except OSError:
                import shutil
                shutil.copyfile(source, target)
    files, rows = {}, {}
    for name, ref in replay['files'].items():
        entry = {'sha256':ref['id'], 'bytes':ref['bytes'], 'rows':ref.get('rows')}
        if name == 'config.yaml' and ref['ext'] == 'json':
            data = yaml.safe_dump(json.loads(store.blob_path(ref['id']).read_text()), allow_unicode=True, sort_keys=False).encode()
            entry = {'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'rows':None}
            store._cache(entry['sha256'], data)
        files[name] = entry
        rows[name] = {**entry,'git_blob':None,'lfs':0}
    metadata = replay['metadata']
    manifest = Manifest.model_validate({**metadata,'record_id':replay_id,'parent':replay.get('parent'),
        'files':files,'source':{**metadata.get('source',{}),'replay':replay}})
    store._insert(manifest,owner,rows,source='server',reproduction_of=reproduction_of)
    return manifest
