"""Evidence readers must expose complete page output and keep source provenance intact."""
import hashlib
import json
import struct
import pytest


def test_parsed_page_preserves_every_block_and_uses_committed_input(lab_env):
    from app.records.files import RecordWriter
    from app.records import store,presentation
    text=json.dumps({'pages':[{'source_file':'manual.pdf','pdf_page':1,'section_path':['표'],
        'blocks':[{'kind':'paragraph','text':f'본문 블록 {n}'} for n in range(53)]}]},ensure_ascii=False)
    digest=hashlib.sha256(text.encode()).hexdigest()
    ref={'kind':'parse','id':digest,'ext':'json','bytes':len(text.encode())}
    writer=RecordWriter(lab_env/'private')
    writer.write_text('inputs/'+digest+'.json',text)
    writer.write_text('config.yaml','parse:\n  op: manual\n')
    manifest=writer.finish(kind='attachment',title='전체 파싱',author='alice',created_at='2026-11-27T00:00:00Z',
        source={'replay':{'parsed_pages':ref,'files':{'inputs/'+digest+'.json':ref}}})
    store.ingest_directory(writer.dir,'alice')
    result=presentation.content(manifest.record_id,'documents',document='manual.pdf')
    assert len(result['item']['blocks'])==53
    assert result['item']['blocks'][-1]['text']=='본문 블록 52'
    assert '본문 블록 52' in result['item']['text']
    assert result['navigation'][0]['pdf_page']==1
    assert presentation.overview(manifest.record_id)['document_stats'][0]['blocks']==53


def test_analysis_report_projects_comparison_and_keeps_estimates_separate():
    from app.records.report_views import project
    report=project('files/paired_report.json',{'all':{'n':590,'scorable':578,'gains':16,'losses':0,
       'previous':{'complete':438},'new':{'complete':454}},'groups':{},'dev_30_token_scenarios':{
       'previous':{'15g15r':{'p95':88072,'over_100k':0}},'new':{'15g15r':{'p95':91383,'over_100k':0,'batches':500}}}})
    assert report['kind']=='paired_summary'
    assert report['comparison'][0]['before_complete']==438
    assert report['comparison'][0]['after_complete']==454
    assert report['tokens'][0]['after_p95']==91383
    assert 'data' not in report


def test_vector_input_and_original_pdf_are_connected_and_downloads_are_scoped(lab_env,test_cfg,monkeypatch):
    from tests.test_replays import exported
    from app.replays.store import ingest_local
    from app.records import store
    from app.api.main import create_app
    from fastapi.testclient import TestClient
    monkeypatch.setenv('GOOGLE_OAUTH_ENABLED','0')
    root=lab_env/'assets'
    result=exported(lab_env,test_cfg,root)
    manifest=ingest_local(root,result['id'],'alice')
    vector=store.vector_rows(manifest.record_id,'index/vectors.npy',0,1)
    metadata=vector['metadata'][0]
    assert len(vector['items'][0])==64
    assert metadata['source_file']=='sample_manual.pdf'
    assert metadata['pdf_pages']
    assert metadata['embedding_text']
    ref=result['manifest']['files']['config.yaml']
    with TestClient(create_app()) as client:
        view=client.get(f'/api/replays/{result["id"]}/view',headers={'Accept-Encoding':'gzip'})
        assert view.headers.get('content-encoding')=='gzip'
        original_info=view.json()['original_document_details'][0]
        assert view.json()['original_documents']==['sample_manual.pdf']
        assert original_info['available'] and original_info['pages']==5
        pdf=client.get(original_info['url'],headers={'Range':'bytes=0-15'})
        assert pdf.status_code==206 and pdf.content.startswith(b'%PDF-')
        assert pdf.headers['content-type']=='application/pdf'
        assert not pdf.headers.get('content-encoding')
        assert pdf.headers['content-disposition'].startswith('inline;')
        assert pdf.headers['content-range'].startswith('bytes 0-15/')
        assert 'private' in pdf.headers['cache-control']
        image=client.get(f'/api/replays/{result["id"]}/page-image',params={'document':'sample_manual.pdf','page':2})
        assert image.status_code==200 and image.headers['content-type']=='image/png'
        assert image.content[:8]==b'\x89PNG\r\n\x1a\n'
        assert min(struct.unpack('>II',image.content[16:24]))>1000
        # Two comparisons may open the same original page before it is cached.
        # Make both writers reach the atomic publication step together.
        import os
        from pathlib import Path
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        original=result['manifest']['original'][0]['asset']
        cached=store.store_dir()/'page_previews'/original['id']/'2-2x.png'
        cached.unlink()
        barrier=Barrier(2)
        replace=os.replace
        def simultaneous_replace(source,target):
            if Path(target)==cached:barrier.wait(timeout=10)
            return replace(source,target)
        monkeypatch.setattr(os,'replace',simultaneous_replace)
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests=[pool.submit(client.get,f'/api/replays/{result["id"]}/page-image',
                                 params={'document':'sample_manual.pdf','page':2}) for _ in range(2)]
            images=[future.result(timeout=20) for future in requests]
        assert all(response.status_code==200 and response.content==image.content for response in images)
        monkeypatch.setattr(os,'replace',replace)
        denied=client.get(f'/api/replays/{result["id"]}/page-image',params={'document':'other.pdf','page':1})
        assert denied.status_code==404
        config=client.get(f'/api/replays/{result["id"]}/assets/{ref["kind"]}/{ref["id"]}.{ref["ext"]}')
        assert config.status_code==200 and config.json()['parse']['op']
        denied=client.get(f'/api/replays/{result["id"]}/assets/settings/{"0"*64}.json')
        assert denied.status_code==404


def test_selected_stage_returns_complete_output_without_preview_truncation(lab_env):
    from app.records.files import RecordWriter
    from app.records import store,presentation
    writer=RecordWriter(lab_env/'private')
    writer.write_jsonl('dataset.jsonl',[{'question_id':'dataset-q1','question':'USB 포트 위치는?'}])
    writer.write_jsonl('results.jsonl',[{'question_id':'q1','question':'USB 포트 위치는?'}])
    writer.write_jsonl('stages/dense_retrieval.jsonl',[{'question_id':'q1','input':{'vector':list(range(64))},
        'output':{'results':[{'chunk_id':f'chunk{n}','score':n/100} for n in range(73)]},'status':'ok'}])
    manifest=writer.finish(kind='attachment',title='입출력 보존',author='alice',created_at='2026-11-27T00:00:00Z')
    store.ingest_directory(writer.dir,'alice')
    result=presentation.content(manifest.record_id,'stages',path='stages/dense_retrieval.jsonl',complete=True)
    assert result['complete'] and len(result['items'])==1
    assert len(result['items'][0]['input']['vector'])==64
    assert len(result['items'][0]['output']['results'])==73
    summary=presentation.content(manifest.record_id,'stages',path='stages/dense_retrieval.jsonl',summary_only=True,query='USB')
    assert summary['total']==1 and summary['items'][0]['question']=='USB 포트 위치는?'
    assert 'input' not in summary['items'][0] and 'output' not in summary['items'][0]


def test_source_comparison_resolves_physical_pages_in_a_partial_parse(lab_env):
    import pytest
    from sqlalchemy.exc import NoResultFound
    from app.records.files import RecordWriter
    from app.records import store,presentation
    pages=[{'source_file':'manual.pdf','pdf_page':n,'blocks':[{'kind':'paragraph','text':f'PDF {n}쪽'}]}
           for n in (1,3,4,5)]
    text=json.dumps({'pages':pages},ensure_ascii=False)
    digest=hashlib.sha256(text.encode()).hexdigest()
    ref={'kind':'parse','id':digest,'ext':'json','bytes':len(text.encode())}
    writer=RecordWriter(lab_env/'private')
    writer.write_text('inputs/'+digest+'.json',text)
    manifest=writer.finish(kind='attachment',title='일부 페이지 파싱',author='alice',created_at='2026-11-27T00:00:00Z',
        source={'replay':{'parsed_pages':ref,'files':{'inputs/'+digest+'.json':ref}}})
    store.ingest_directory(writer.dir,'alice')
    assert presentation.content(manifest.record_id,'documents',page=3)['item']['pdf_page']==4
    physical=presentation.content(manifest.record_id,'documents',pdf_page=3)
    assert physical['item']['pdf_page']==3 and physical['pdf_pages_max']==5
    assert not presentation.content(manifest.record_id,'documents',pdf_page=2)['item']['text']
    with pytest.raises(NoResultFound):
        presentation.content(manifest.record_id,'documents',document='not-in-this-experiment.pdf',pdf_page=1)


def test_vector_provenance_keeps_the_exact_saved_input_even_when_empty(lab_env):
    import numpy as np
    from app.records.files import RecordWriter
    from app.records import store
    writer=RecordWriter(lab_env/'private')
    np.save(writer.path('index/vectors.npy'),np.ones((1,4),dtype='float32'))
    np.save(writer.path('files/unrelated.npy'),np.ones((1,4),dtype='float32'))
    writer.write_jsonl('index/vector_manifest.jsonl',[{'vector_row':0,'index':'body','chunk_id':'c1'}])
    writer.write_jsonl('index/repr.jsonl',[{'index':'body','chunk_id':'c1','text':''}])
    writer.write_jsonl('index/chunks.jsonl',[{'chunk_id':'c1','text':'원문에만 있는 본문','source_file':'manual.pdf'}])
    manifest=writer.finish(kind='attachment',title='정확한 임베딩 입력',author='alice',created_at='2026-11-27T00:00:00Z')
    store.ingest_directory(writer.dir,'alice')
    assert store.vector_rows(manifest.record_id,'index/vectors.npy')['metadata'][0]['embedding_text']==''
    assert store.vector_rows(manifest.record_id,'files/unrelated.npy')['metadata']==[]


def test_reproduction_plan_checks_question_set_config_identity_and_shared_cache(lab_env,test_cfg):
    from types import SimpleNamespace
    from app.records.files import RecordWriter
    from app.records import store
    from app.api.routes.records import reproduction_plan
    request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(submission_commit_sha='b'*40)))
    for case in ('missing_questions','changed_config','missing_cache'):
        writer=RecordWriter(lab_env/'private')
        writer.write_text('config.yaml',test_cfg.to_yaml())
        if case!='missing_questions':writer.write_jsonl('dataset.jsonl',[{'question_id':'q1','question':'질문'}])
        manifest=writer.finish(kind='evaluation',title=case,author='alice',created_at='2026-11-27T00:00:00Z',
            code={'commit':'a'*40},config_hash='bad' if case=='changed_config' else test_cfg.config_hash(),
            source={'replay':{'files':{}}} if case=='missing_cache' else {})
        store.ingest_directory(writer.dir,'alice')
        plan=reproduction_plan(manifest.record_id,request)
        assert not plan['ready']
        assert plan['issue']['code']=={'missing_questions':'not_runnable','changed_config':'configuration','missing_cache':'cache_assets'}[case]


@pytest.mark.parametrize('proof',['parse_provenance','index_trace','wrong_hash','later_commit','conflicting_hash'])
def test_original_recovery_uses_source_hash_and_the_records_own_commit(lab_env,test_cfg,monkeypatch,proof):
    """Old attachments can lack original refs; another PDF with the same name is never sufficient."""
    from tests.test_records import make_team_repo,git
    from tests.test_replays import exported
    from app.replays.assets import encode,put
    from app.records import store,presentation
    from app.api.main import create_app
    from fastapi.testclient import TestClient
    monkeypatch.setenv('GOOGLE_OAUTH_ENABLED','0')
    work,remote=make_team_repo(lab_env/'git')
    result=exported(lab_env,test_cfg,work)
    replay=result['manifest']
    original=replay['original'][0]['asset']
    replay['original']=[]
    replay['metadata']['documents']=[]
    if proof!='index_trace':
        replay['files'].pop('index/build_trace.jsonl',None)
        parsed=put(work,'parse',data=encode({'pages':[{'source_file':'sample_manual.pdf','pdf_page':2,
            'blocks':[{'kind':'paragraph','text':'저장된 파싱 본문'}],
            'provenance':{'source_sha256':'0'*64 if proof=='wrong_hash' else original['id']}}]}))
        replay['parsed_pages']=parsed
        replay['files']['inputs/'+parsed['id']+'.json']=parsed
    if proof=='conflicting_hash':
        replay['metadata']['documents']=[{'file':'sample_manual.pdf','sha256':'1'*64}]
    old_manifest=work/result['path']
    old_manifest.unlink()
    raw=encode(replay)
    rid=hashlib.sha256(raw).hexdigest()
    (old_manifest.parent/(rid+'.replay.json')).write_bytes(raw)
    if proof=='later_commit':
        git(work,'add','experiment-data/parse','experiment-data/chuck','experiment-data/vector',
            'experiment-data/settings','experiment-data/question','experiment-data/replay')
    else:git(work,'add','experiment-data')
    git(work,'commit','-qm','Commit exact source evidence')
    source_commit=git(work,'rev-parse','HEAD')
    if proof=='later_commit':
        git(work,'add','experiment-data/original')
        git(work,'commit','-qm','Add original PDF only after the record')
    git(work,'push','-q','origin','HEAD:main')
    monkeypatch.setenv('RAG_RECORD_GIT_REMOTE',str(remote))
    sync=store.sync('alice')
    assert not sync['problems'] and rid in sync['added']
    record=store.get_record(rid)
    assert record['git_commit']==source_commit
    descriptor=next(item for item in presentation.overview(rid)['original_document_details'] if item['source_file']=='sample_manual.pdf')
    allowed=proof in ('parse_provenance','index_trace')
    assert descriptor['available']==allowed
    with TestClient(create_app()) as client:
        pdf=client.get(f'/api/replays/{rid}/original',params={'document':'sample_manual.pdf'})
        image=client.get(f'/api/replays/{rid}/page-image',params={'document':'sample_manual.pdf','page':2})
        assert pdf.status_code==(200 if allowed else 404)
        assert image.status_code==(200 if allowed else 404)
    if allowed:
        assert descriptor['asset_id']==original['id'] and descriptor['pages']==5
        assert proof in descriptor['verified_by']
        page=presentation.content(rid,'documents',document='sample_manual.pdf',pdf_page=2)
        assert page['pdf_pages_max']==5 and page['original']['available']
    else:
        assert descriptor['reason'] and not descriptor['url']


def test_original_endpoints_require_browser_authentication(lab_env,monkeypatch):
    from app.api.main import create_app
    from fastapi.testclient import TestClient
    monkeypatch.setenv('GOOGLE_OAUTH_ENABLED','1')
    monkeypatch.setenv('GOOGLE_OAUTH_CLIENT_ID','test-client')
    monkeypatch.setenv('GOOGLE_OAUTH_CLIENT_SECRET','test-secret')
    monkeypatch.setenv('GOOGLE_OAUTH_SESSION_SECRET','x'*40)
    monkeypatch.setenv('GOOGLE_OAUTH_ALLOWED_EMAILS','alice@example.com')
    monkeypatch.setenv('GOOGLE_OAUTH_REDIRECT_URI','http://localhost/api/auth/google/callback')
    with TestClient(create_app()) as client:
        for endpoint in ('original','page-image'):
            response=client.get('/api/replays/'+'a'*64+'/'+endpoint,params={'document':'manual.pdf'})
            assert response.status_code==401


def test_catalog_sql_pages_keep_stable_ties_and_compact_projection(lab_env):
    from app.records.files import RecordWriter
    from app.records import store
    values=[0.8,None,0.8,'0.99',0.1]
    ids=[]
    for n,value in enumerate(values):
        writer=RecordWriter(lab_env/'private',record_id=f'rec_20261127T100000_{n:08x}')
        writer.write_json('result.json',{'done':True})
        manifest=writer.finish(kind='attachment',title=f'실험 {n}',author='alice',created_at='2026-11-27T10:00:00Z',
            metrics={'hit@5':value},source={'kind':'web_experiment_published','dataset':'dev',
                                          'replay':{'large_metadata':'x'*10000,'files':{}}})
        store.ingest_directory(writer.dir,'alice');ids.append(manifest.record_id)
    full=store.list_records(limit=20)
    compact=store.list_records(limit=20,compact=True)
    assert [r['record_id'] for r in full['records']]==list(reversed(ids))
    assert compact['total']==5 and compact['records'][0]['origin']=={'kind':'web_experiment_published','dataset':'dev'}
    assert compact['offset']==0 and compact['limit']==20
    assert set(compact['records'][0]['metrics'])=={'hit@5','context_evidence_complete_rate','n_cases','n_questions','latency_p50_ms','cost_avg_usd'}
    assert 'replay' in full['records'][0]['origin']
    expected=[ids[2],ids[0],ids[4],ids[3],ids[1]]
    pages=[store.list_records(sort='hit@5',offset=n,limit=2,compact=True) for n in (0,2,4)]
    assert [r['record_id'] for page in pages for r in page['records']]==expected
    assert all(page['total']==5 for page in pages)
    assert store.list_records(offset=100,limit=2,compact=True)['total']==5
