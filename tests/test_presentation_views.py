"""Evidence readers must expose complete page output and keep source provenance intact."""
import hashlib
import json
import struct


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
    writer.write_jsonl('stages/dense_retrieval.jsonl',[{'question_id':'q1','input':{'vector':list(range(64))},
        'output':{'results':[{'chunk_id':f'chunk{n}','score':n/100} for n in range(73)]},'status':'ok'}])
    manifest=writer.finish(kind='attachment',title='입출력 보존',author='alice',created_at='2026-11-27T00:00:00Z')
    store.ingest_directory(writer.dir,'alice')
    result=presentation.content(manifest.record_id,'stages',path='stages/dense_retrieval.jsonl',complete=True)
    assert result['complete'] and len(result['items'])==1
    assert len(result['items'][0]['input']['vector'])==64
    assert len(result['items'][0]['output']['results'])==73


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
