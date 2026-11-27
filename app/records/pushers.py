"""Conservative attribution from GitHub PushEvents, fetched only during Git sync.

Git authors and API callers are never treated as pushers. No new credential is
issued: optional gh uses the runner's existing GitHub connection. Failure is not
an experiment/sync failure; unknown remains unknown. Evidence is append-only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from urllib.parse import urlsplit

from sqlalchemy import inspect, select

from app.records import gitrepo
from app.storage import db
from app.storage.models import ExperimentRecord, RecordPushEvidence


_TIMEOUT = 8
_JQ = '[.[] | select(.type == "PushEvent") | {id:.id,repo:.repo.name,actor:.actor.login,ref:.payload.ref,head:.payload.head,created_at:.created_at}]'


def github_repository(remote: str) -> str | None:
    if remote.startswith('git@github.com:'):
        path = remote.removeprefix('git@github.com:')
    else:
        parsed = urlsplit(remote)
        if parsed.hostname != 'github.com' or parsed.scheme not in {'https', 'ssh'}:
            return None
        path = parsed.path.lstrip('/')
    path = path.removesuffix('.git')
    return path if re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', path) else None


def _events(repository: str) -> list[dict] | None:
    binary = shutil.which('gh')
    if binary is None:
        return None
    try:
        result = subprocess.run([binary, 'api', '--hostname', 'github.com',
            f'repos/{repository}/events?per_page=100', '--jq', _JQ], capture_output=True, text=True,
            timeout=_TIMEOUT, env={**os.environ, 'GH_PROMPT_DISABLED':'1'})
        if result.returncode or len(result.stdout) > 1024*1024:
            return None
        events = json.loads(result.stdout)
        return events if isinstance(events, list) else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def for_records(record_ids: list[str]) -> dict[str, dict]:
    if not record_ids or not inspect(db.get_engine()).has_table(RecordPushEvidence.__tablename__):
        return {}
    return {row['record_id']: row for row in db.rows(select(RecordPushEvidence)
                .where(RecordPushEvidence.record_id.in_(record_ids)))}


def refresh(repo, heads: dict[str, str]) -> dict:
    repository = github_repository(gitrepo.remote())
    if not repository:
        return {'status':'unsupported', 'matched':0}
    events = _events(repository)
    if events is None:
        return {'status':'unavailable', 'provider':'github', 'matched':0}
    verified = {}
    for event in events[:100]:
        if not isinstance(event, dict):
            continue
        actor, ref, head = (event.get(key) for key in ('actor', 'ref', 'head'))
        if (str(event.get('repo', '')).casefold() != repository.casefold()
                or not isinstance(actor, str) or not re.fullmatch(r'[A-Za-z0-9-]{1,39}(?:\[bot\])?', actor)
                or not isinstance(ref, str) or not ref.startswith('refs/heads/')
                or not isinstance(head, str) or not re.fullmatch(r'[0-9a-f]{40}', head)
                or not str(event.get('id','')).isdigit() or not isinstance(event.get('created_at'), str)):
            continue
        branch = ref.removeprefix('refs/heads/')
        if branch not in heads:
            continue
        if head != heads[branch] and (not gitrepo.has_commit(repo, head) or gitrepo.run(
                ['merge-base', '--is-ancestor', head, heads[branch]], repo, check=False).returncode):
            continue
        verified.setdefault((head, branch), event)
    records = db.rows(select(ExperimentRecord.record_id, ExperimentRecord.git_commit, ExperimentRecord.branches)
                      .where(ExperimentRecord.source == 'git'))
    known = for_records([record['record_id'] for record in records])
    count = 0
    from app.schemas.models import utcnow
    for record in records:
        if record['record_id'] in known:
            continue
        for branch in record['branches'] or []:
            event = verified.get((record['git_commit'], branch))
            if event:
                db.add(RecordPushEvidence(record_id=record['record_id'], provider='github', repository=repository,
                    actor=event['actor'], commit_sha=event['head'], ref=event['ref'], event_id=str(event['id']),
                    occurred_at=event['created_at'], verified_at=utcnow().isoformat()))
                count += 1
                break
    return {'status':'checked', 'provider':'github', 'events':len(events), 'matched':count}
