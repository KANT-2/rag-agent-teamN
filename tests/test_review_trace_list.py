"""Large history lists must not hydrate full RAG artifacts or query per row."""
from app.learning import traces
from app.storage import db, run_records
from app.storage.models import Run, StageTrace, WorkOutput


def test_trace_list_batches_metadata_and_keeps_answer_verdict(lab_env, monkeypatch):
    from app.schemas.models import utcnow
    now=utcnow().isoformat()
    with db.transaction() as session:
        for i in range(240):
            session.add(Run(run_id=f'r{i}',trace_id=f't{i}',question='토너 교체',created_at=now,created_by='alice',status='ok',result_path='runs/must-not-read.json'))
            for key,output in [('llm_generation',{'answer':'새 토너를 넣어요'}),('citation_validation',{'status':'valid','citations':[{'source_file':'manual.pdf','pdf_page':2}]})]:
                session.add(StageTrace(stage_id=f'{i}-{key}',trace_id=f't{i}',run_id=f'r{i}',stage_name=key,stage_type='online',seq=1,start_time=now,status='ok',output_reference={'inline':output}))
        session.add(WorkOutput(attempt_id='old',work_id='w',stage='generation',config={},summary={},payload={'large':'x'*1_000_000},trace_id='unused',inputs={},started_at=now,completed_at=now))
    monkeypatch.setattr(traces,'load_cases',lambda:[{'question':'토너 교체','gold_source_file':'manual.pdf','gold_pdf_pages':[2]}])
    monkeypatch.setattr(run_records,'get_run',lambda *a: (_ for _ in ()).throw(AssertionError('list opened full run')))
    count=[]
    from sqlalchemy import event
    event.listen(db.get_engine(),'before_cursor_execute',lambda conn,cursor,sql,*args:count.append(sql) if sql.lstrip().upper().startswith('SELECT') else None)
    result=traces.list_view('bob',limit=50)
    assert result['total']==240 and len(result['records'])==50
    assert all(row['answer_preview']=='새 토너를 넣어요' and row['gold_used'] is True for row in result['records'])
    assert len(count)==4


def test_large_stage_outputs_are_projected_in_one_batch(lab_env,monkeypatch):
    from app.storage.artifacts import write_json
    from app.schemas.models import utcnow
    now=utcnow().isoformat()
    for i in range(3):
        db.add(Run(run_id=f'r{i}',trace_id=f't{i}',created_at=now,created_by='alice',status='ok',question='질문'))
        for key,value in [('llm_generation',{'answer':'실제 답 첫 줄\n'+('x'*100000)}),('citation_validation',{'status':'valid'})]:
            path=f'traces/{i}-{key}.json';write_json(path,value)
            db.add(StageTrace(stage_id=f'{i}-{key}',trace_id=f't{i}',run_id=f'r{i}',stage_name=key,stage_type='online',seq=1,start_time=now,status='ok',output_reference={'artifact':path}))
    monkeypatch.setattr(traces,'read_json',lambda *args:(_ for _ in ()).throw(AssertionError('list read a complete artifact')))
    result=traces.list_view('bob')
    assert len(result['records'])==3
    assert all(row['answer_preview']=='실제 답 첫 줄' and row['validation']=='valid' for row in result['records'])
