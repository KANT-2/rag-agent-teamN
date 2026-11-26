def test_work_search_matches_every_source_and_nickname(lab_env):
    from app.experiments.workbench import records
    from app.storage import db, team_members
    from app.storage.models import RagWork
    from app.schemas.models import utcnow
    now=utcnow().isoformat()
    db.add(RagWork(work_id='w',owner='alice',name='우리 실험',source_file='first.pdf',source_version='v',question='',state={'source_files':['first.pdf','laser_manual.pdf'],'outputs':{}},created_at=now,updated_at=now))
    team_members.rename('alice','형준')
    for query in [' laser ', '형준']:
        assert records.list_work('bob',query)[0]['work_id']=='w'


def test_version_search_includes_nickname_and_trims(lab_env):
    from app.storage import team_members
    from app.experiments.catalog import page
    team_members.rename('alice','형준')
    rows=[{'record_id':'one','created_by':'alice','created_at':'','status':'done'}]
    assert page(rows,offset=0,limit=12,search=' 형준 ',searchable=lambda row:[])['total']==1
