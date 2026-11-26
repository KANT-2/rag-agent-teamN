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


def test_artifact_search_uses_visible_question_title(lab_env):
    from app.storage import db
    from app.storage.models import Run
    from app.storage.artifacts import write_json,list_artifacts
    write_json('runs/r.json',{'answer':'바꿔요'})
    db.add(Run(run_id='r',trace_id='t',question='토너를 바꾸려면?',created_at='2026-11-26T00:00:00+00:00',created_by='alice',status='ok',result_path='runs/r.json'))
    rows=list_artifacts('runs','bob',' 토너 ')
    assert rows[0]['title']=='토너를 바꾸려면?' and rows[0]['path']=='runs/r.json'

def test_same_pdf_and_read_settings_reuse_saved_parse(lab_env,test_cfg):
    from app.pipeline.offline import parse_document,list_pdfs
    from app.observability.tracer import Tracer
    first=parse_document(list_pdfs()[0],test_cfg,Tracer(record=False),'first',None)
    second=parse_document(list_pdfs()[0],test_cfg,Tracer(record=False),'second',None)
    assert first.summary['cache_hit'] is False and second.summary['cache_hit'] is True
