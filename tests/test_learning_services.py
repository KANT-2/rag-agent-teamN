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
    from app.learning.journey import journey
    route=journey('embedding','index',built.index_version,'alice')
    assert route['counts']['vectors']>0 and route['counts']['pages']==5
    assert [row['stage'] for row in route['lineage']]==['pdf','chunking','embedding']
    assert route['lineage'][1]['config']==test_cfg.chunking.model_dump()
    mapped=embedding.map_view(built.index_version,'alice',query='용지 걸림')
    assert mapped['points'] and mapped['query_point'] and len(mapped['head'])==12
    assert mapped['neighbours'] and all(row['text'] and row['label'] and row['pdf_pages'] for row in mapped['neighbours'])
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


def test_private_work_vectors_and_trace_snapshot_stay_owner_scoped(lab_env,test_cfg,monkeypatch):
    from app.experiments.workbench import records,steps
    monkeypatch.setattr(records,'baseline_config',lambda:test_cfg)
    created=records.create(records.WorkRequest(source_files=['sample_manual.pdf']),'alice')
    work_id=created['work_id']
    for stage in ('parse','chunking','embed','generation'):
        record=records.get_record(work_id,'alice')
        config=record['state']['configs'][stage]
        steps.run(work_id,'alice',stage,steps.StepRequest(config=config,revision=record['revision'],question='용지 걸림' if stage=='generation' else None),None)
    record=records.get_record(work_id,'alice')
    generation=records.read_output(record['state']['outputs']['generation'])
    index=records.read_output(record['state']['outputs']['embed'])['summary']['index_version']
    from app.learning.journey import journey
    route=journey('embedding','work',record['state']['outputs']['embed'],'alice')
    actual=records.read_output(record['state']['outputs']['embed'])['summary']
    assert route['counts']['vectors']>0 and route['counts']['dimension']==actual['vector_dimension']>0
    assert [row['stage'] for row in route['lineage']]==['pdf','chunking','embedding']
    from app.experiments.workbench.results import result_page
    embedded=records.read_output(record['state']['outputs']['embed'],payload=True)
    page=result_page(embedded,'embed',{},0,8,preview=True,pdf_page=None)
    assert page['index_version']==index and page['rows']
    with pytest.raises(NoResultFound):embedding.map_view(index,'bob')
    with pytest.raises(NoResultFound):traces.view(generation['trace_id'],'bob')
    snapshot=traces.view(generation['trace_id'],'alice')
    assert snapshot['index_version']==index and snapshot['answer'] and snapshot['citations']
    config=record['state']['configs']['generation']
    changed={**config,'params':{**config.get('params',{}),'temperature':1.5}}
    records.apply_stage_config(work_id,'alice','generation',records.StageConfigRequest(config=changed,revision=record['revision']))
    assert traces.view(generation['trace_id'],'alice')['config']['generation']==snapshot['config']['generation']


def test_data_version_forms_and_standalone_embedding_results(lab_env,test_cfg,monkeypatch):
    from app.config import Step
    from app.experiments import version_jobs,data_versions
    from app.workers.worker import run_next
    monkeypatch.setattr(examples,'baseline_config',lambda:test_cfg)
    def create(stage,request):
        job=version_jobs.enqueue(stage,request,'alice',total=3)
        assert run_next()
        return data_versions.VersionRef(kind='version',record_id=job['job_id'])
    parsed=create('pdf',data_versions.ParseVersion(filename='sample_manual.pdf',parse=test_cfg.parse))
    chunked=create('chunking',data_versions.ChunkVersion(source=parsed,chunking=test_cfg.chunking))
    embedded=create('embedding',data_versions.EmbedVersion(source=chunked,embed=Step(op='hash',params={'dim':32})))
    for reference,source_stage,stage in [(chunked,'chunking','embed'),(embedded,'embedding','retrieval')]:
        preview=examples.compare(examples.ExampleRequest(stage=stage,source=reference,source_stage=source_stage),'alice')
        assert preview['source']['filename']=='sample_manual.pdf'
        with pytest.raises(NoResultFound):
            examples.compare(examples.ExampleRequest(stage=stage,source=reference,source_stage=source_stage),'bob')
    result=examples.compare(examples.ExampleRequest(stage='chunking',source=parsed,source_stage='pdf',current=test_cfg.chunking.model_dump(),changed=test_cfg.chunking.model_dump()),'alice')
    assert result['source']['filename']=='sample_manual.pdf'
    mapped=embedding.map_view(None,'alice',source_kind='version',record_id=embedded.record_id)
    assert mapped['dimension']==32 and mapped['points']
    terms=embedding.word_view(None,'alice',source_kind='version',record_id=embedded.record_id)
    assert terms['terms'] and terms['neighbours']
    stored_ids={row.chunk_id for row in data_versions._chunks(chunked,'alice')}
    local=examples.compare(examples.ExampleRequest(stage='bm25',source=chunked,source_stage='chunking',question='용지',current={'top_k':1},changed={'top_k':3}),'alice')
    assert local['changed']['rows'] and {row['chunk_id'] for row in local['changed']['rows']}<=stored_ids
    dense=examples.ExampleRequest(stage='dense',source=embedded,source_stage='embedding',question='용지',current={'top_k':1},changed={'top_k':3})
    assert examples.compare(dense,'alice')['requires_execution']
    dense.execute=dense.confirm_cost=True
    calculated=examples.compare(dense,'alice')
    assert not calculated['requires_execution']
    assert calculated['current']['count']==1 and calculated['changed']['count']==3
    assert {row['chunk_id'] for row in calculated['changed']['rows']}<=stored_ids
    assert not examples.compare(dense.model_copy(update={'execute':False,'confirm_cost':False}),'alice')['requires_execution']
    with pytest.raises(NoResultFound):embedding.map_view(None,'bob',source_kind='version',record_id=embedded.record_id)


def test_top_k_example_reuses_actual_completed_work_chunks(lab_env,test_cfg,monkeypatch):
    from app.experiments.workbench import records,steps
    from app.config import baseline_config
    monkeypatch.setattr(records,'baseline_config',lambda:test_cfg)
    monkeypatch.setattr(examples,'baseline_config',lambda:test_cfg)
    work=records.create(records.WorkRequest(source_files=['sample_manual.pdf']),'alice')
    for stage in ['parse','chunking']:
        current=records.get_record(work['work_id'],'alice')
        assert stage in records.get_work(work['work_id'],'alice')['ready']
        if stage=='parse': assert 'embed' not in records.get_work(work['work_id'],'alice')['ready']
        config=current['state']['configs'][stage]
        if stage=='chunking':config={'levels':[{'name':'chunk','steps':[{'op':'recursive','params':{'size':45,'overlap':0}}]}]}
        steps.run(work['work_id'],'alice',stage,steps.StepRequest(config=config,revision=current['revision']),None)
    current=records.get_record(work['work_id'],'alice')
    stored=records.read_output(current['state']['outputs']['chunking'],payload=True)['payload']['rows']
    result=examples.compare(examples.ExampleRequest(stage='bm25',work_id=work['work_id'],question='용지',current={'step':{'op':'bm25','params':{'top_k':30}}},changed={'step':{'op':'bm25','params':{'top_k':1}}}),'alice')
    assert len(result['changed']['rows'])>1
    assert result['changed']['rows'][0]['included'] and not result['changed']['rows'][1]['included']
    assert {row['chunk_id'] for row in result['changed']['rows']} <= {row['chunk_id'] for row in stored}
