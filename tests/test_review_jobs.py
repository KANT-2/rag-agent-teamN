from datetime import datetime,timedelta,timezone
import pytest
from sqlalchemy.exc import NoResultFound

def test_only_own_recent_unacknowledged_failures_badge(lab_env):
    from app.workers import queue
    from app.storage import db
    from app.storage.models import Job
    from app.schemas.models import utcnow
    now=utcnow()
    for id,owner,age in [('own','alice',1),('old','alice',8),('team','bob',1)]:
        stamp=(now-timedelta(days=age)).isoformat()
        db.add(Job(job_id=id,owner=owner,kind='build_index',payload={},status='failed',progress={},created_at=stamp,updated_at=stamp))
    assert queue.visible_counts('alice')['my_unacknowledged_failed']==1
    with pytest.raises(NoResultFound):queue.acknowledge('team','alice')
    queue.acknowledge('own','alice');queue.acknowledge('own','alice')
    assert queue.visible_counts('alice')['my_unacknowledged_failed']==0
    assert next(x for x in queue.list_visible('alice') if x['job_id']=='own')['acknowledged']
    assert not next(x for x in queue.list_visible('bob') if x['job_id']=='own')['acknowledged']

def test_korean_today_crosses_utc_date_boundary():
    from app.local_time import today_start
    assert today_start(datetime(2026,11,25,16,tzinfo=timezone.utc)).isoformat()=='2026-11-25T15:00:00+00:00'

def test_home_uses_korean_today_and_recent_counts(lab_env,monkeypatch):
    from app.experiments import home_overview
    from app.storage import db
    from app.storage.models import Run,StageTrace
    now=datetime(2026,11,25,16,tzinfo=timezone.utc)
    monkeypatch.setattr(home_overview,'utcnow',lambda:now)
    for id,stamp in [('today','2026-11-25T15:30:00+00:00'),('week','2026-11-24T14:00:00+00:00')]:
        db.add(Run(run_id=id,trace_id=id,question='토너',created_at=stamp,created_by='alice',status='ok'))
        db.add(StageTrace(stage_id=id,trace_id=id,run_id=id,stage_name='llm_generation',stage_type='online',seq=1,start_time=stamp,status='ok',output_reference={'inline':{'answer':'토너를 바꿔요\n다음 줄'}}))
    result=home_overview.overview('bob')
    assert result['today_arrival_counts']['manual']==1 and result['recent_arrival_counts']['manual']==2
    assert result['arrivals']['manual'][0]['answer_preview']=='토너를 바꿔요'
