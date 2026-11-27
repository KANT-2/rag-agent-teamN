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
        db.add(Job(job_id=id,owner=owner,kind='reproduce_record',payload={},status='failed',progress={},created_at=stamp,updated_at=stamp))
    assert queue.visible_counts('alice')['my_unacknowledged_failed']==1
    with pytest.raises(NoResultFound):queue.acknowledge('team','alice')
    queue.acknowledge('own','alice');queue.acknowledge('own','alice')
    assert queue.visible_counts('alice')['my_unacknowledged_failed']==0
    assert next(x for x in queue.list_visible('alice') if x['job_id']=='own')['acknowledged']
    assert not next(x for x in queue.list_visible('bob') if x['job_id']=='own')['acknowledged']

def test_korean_today_crosses_utc_date_boundary():
    from app.local_time import today_start
    assert today_start(datetime(2026,11,25,16,tzinfo=timezone.utc)).isoformat()=='2026-11-25T15:00:00+00:00'
