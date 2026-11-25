import asyncio
import json
import pytest
from starlette.requests import Request
from fastapi import HTTPException
from sqlalchemy.exc import NoResultFound
from app.learning import examples,embedding,traces


def test_examples_use_current_actual_work_and_generate_only_on_click(lab_env,test_cfg,monkeypatch):
    from app.experiments.workbench import records
    monkeypatch.setattr(examples,'baseline_config',lambda:test_cfg)
    monkeypatch.setattr(records,'baseline_config',lambda:test_cfg)
    work=records.create(records.WorkRequest(source_files=['sample_manual.pdf']),'alice')
    for stage,current,changed in [
        ('parse',{'op':'pymupdf','params':{'strip_breadcrumb':False}},{'op':'pymupdf','params':{'strip_breadcrumb':True}}),
        ('chunking',test_cfg.chunking.model_dump(),test_cfg.chunking.model_dump()),
        ('bm25',{'top_k':1},{'top_k':3}),
        ('context',test_cfg.context.model_dump(),test_cfg.context.model_dump()),
        ('prompt',test_cfg.prompt.model_dump(),test_cfg.prompt.model_dump())]:
        result=examples.compare(examples.ExampleRequest(stage=stage,work_id=work['work_id'],current=current,changed=changed),'alice')
        assert result['source']['filename']=='sample_manual.pdf'
        assert result['source']['page']>1
        assert not result['requires_execution']
    with pytest.raises(NoResultFound): examples.compare(examples.ExampleRequest(stage='parse',work_id=work['work_id']),'bob')
    req=examples.ExampleRequest(stage='generation',work_id=work['work_id'],current={'op':'mock','params':{'model':'mock'}},changed={'op':'mock','params':{'model':'mock'}},execute=True)
    with pytest.raises(ValueError,match='비용'):examples.compare(req,'alice')
    req.confirm_cost=True
    assert examples.compare(req,'alice')['current']['text']


def test_real_index_map_words_fusion_trace_and_private_access(lab_env,test_cfg):
    from conftest import write_dataset
    from app.pipeline.offline import build_index
    from app.pipeline.online import run_query
    write_dataset(lab_env,[{'question_id':'q','question':'용지 걸림','gold_pdf_pages':[2]}])
    built=build_index(test_cfg,'alice')
    mapped=embedding.map_view(built.index_version,'alice',query='용지 걸림')
    assert mapped['points'] and mapped['query_point'] and len(mapped['head'])==12
    assert len(embedding.word_view(built.index_version,'alice')['neighbours'])==8
    req=examples.ExampleRequest(stage='fusion',index_version=built.index_version,question='용지 걸림',current={'step':{'op':'rrf'},'top_k':3,'dense_weight':0,'bm25_weight':1},changed={'step':{'op':'rrf'},'top_k':3,'dense_weight':1,'bm25_weight':0},execute=True,confirm_cost=True)
    fused=examples.compare(req,'alice')
    assert fused['current']['rankings'] and fused['changed']['rows']
    assert not examples.compare(req.model_copy(update={'execute':False}),'alice')['requires_execution']
    answer=run_query('용지 걸림',test_cfg,built.index_version,created_by='alice',generate=True)
    summary=traces.view(answer['trace_id'],'alice')
    assert summary['answer'] and summary['citations'] and summary['config']
    listed=traces.list_view('alice',category='questions')
    assert answer['trace_id'] in {row['trace_id'] for row in listed['records']}
    assert answer['trace_id'] not in {row['trace_id'] for row in traces.list_view('alice',category='work')['records']}
    clone=traces.open_work(answer['trace_id'],'alice')
    assert clone['work_id']


def test_request_size_guard_without_testclient():
    from app.api.routes.learning import body
    async def receive():return {'type':'http.request','body':b' '*65537,'more_body':False}
    request=Request({'type':'http','headers':[]},receive)
    with pytest.raises(HTTPException) as caught:asyncio.run(body(request,examples.ExampleRequest))
    assert caught.value.status_code==413
