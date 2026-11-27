"""Only exact, provider-authenticated commit/ref events prove a pusher."""
import subprocess

import pytest
from sqlalchemy import select, update

from app.records import pushers, store
from app.storage import db
from app.storage.models import ExperimentRecord, RecordPushEvidence

COMMIT='a'*40


def record(lab_env):
    from app.records.files import RecordWriter
    writer=RecordWriter(lab_env/'event-record')
    writer.write_text('notes.md','Committed evidence\n')
    manifest=writer.finish(kind='attachment',title='출처',author='author',created_at='2026-11-27T00:00:00Z')
    store.ingest_directory(writer.dir,'git-author@example.test')
    db.execute(update(ExperimentRecord).where(ExperimentRecord.record_id==manifest.record_id).values(
        source='git',git_commit=COMMIT,branches=['main'],shared_by='past-sync-requester'))
    return manifest.record_id


def event(**values):
    return {'id':'123','repo':'org/team','actor':'Actual-Pusher','ref':'refs/heads/main',
            'head':COMMIT,'created_at':'2026-11-27T00:00:00Z',**values}


def setup(monkeypatch, events):
    monkeypatch.setattr(pushers.gitrepo,'remote',lambda:'https://github.com/org/team.git')
    monkeypatch.setattr(pushers,'_events',lambda repository:events)
    monkeypatch.setattr(pushers.gitrepo,'has_commit',lambda *a:False)


def test_exact_event_is_saved_and_old_verification_survives_resync(lab_env,monkeypatch):
    rid=record(lab_env)
    setup(monkeypatch,[event()])
    assert pushers.refresh(lab_env,{'main':COMMIT})['matched']==1
    result=store.get_record(rid)
    assert result['owner']=='git-author@example.test' and result['shared_by']=='past-sync-requester'
    assert result['attribution']['pusher']=='Actual-Pusher'
    assert result['attribution']['pusher_verified']
    setup(monkeypatch,[event(actor='Different-Pusher',id='456')])
    assert pushers.refresh(lab_env,{'main':COMMIT})['matched']==0
    assert store.list_records()['records'][0]['attribution']['pusher']=='Actual-Pusher'
    setup(monkeypatch,None)
    assert pushers.refresh(lab_env,{'main':COMMIT})['status']=='unavailable'
    assert store.get_record(rid)['attribution']['pusher']=='Actual-Pusher'


@pytest.mark.parametrize('events', [[],[event(head='b'*40)],[event(ref='refs/heads/other')],
    [event(repo='different/repository')],[event(head=COMMIT,actor='')]])
def test_unknown_different_commit_ref_or_repository_never_becomes_the_author(lab_env,monkeypatch,events):
    rid=record(lab_env)
    setup(monkeypatch,events)
    assert pushers.refresh(lab_env,{'main':COMMIT,'other':COMMIT})['matched']==0
    assert db.rows(select(RecordPushEvidence))==[]
    assert store.get_record(rid)['attribution']['pusher'] is None
    assert not store.get_record(rid)['attribution']['pusher_verified']


def test_missing_connection_timeout_and_bad_response_are_nonblocking(monkeypatch):
    monkeypatch.setattr(pushers.shutil,'which',lambda name:None)
    assert pushers._events('org/team') is None
    monkeypatch.setattr(pushers.shutil,'which',lambda name:'/usr/bin/gh')
    def timeout(*a,**kw):raise subprocess.TimeoutExpired('gh',8)
    monkeypatch.setattr(pushers.subprocess,'run',timeout)
    assert pushers._events('org/team') is None
    monkeypatch.setattr(pushers.subprocess,'run',lambda *a,**kw:subprocess.CompletedProcess('gh',1,'','credential-not-exposed'))
    assert pushers._events('org/team') is None
    monkeypatch.setattr(pushers.subprocess,'run',lambda *a,**kw:subprocess.CompletedProcess('gh',0,'not-json',''))
    assert pushers._events('org/team') is None


def test_origin_repository_detection_is_host_bound():
    assert pushers.github_repository('https://github.com/org/team.git')=='org/team'
    assert pushers.github_repository('git@github.com:org/team.git')=='org/team'
    assert pushers.github_repository('ssh://git@github.com/org/team.git')=='org/team'
    assert pushers.github_repository('https://github.com.evil.test/org/team.git') is None
    assert pushers.github_repository('/local/repository.git') is None
