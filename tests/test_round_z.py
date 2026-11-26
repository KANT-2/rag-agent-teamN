import json
from pathlib import Path
import subprocess

from app.api.routes.learning import result_journey
from app.experiments import data_versions as versions
from app.learning.journey import journey


def test_reflection_sends_an_author_and_valid_preserved_note_content(lab_env, test_cfg):
    from app.experiments import notes, runner
    output=subprocess.check_output(['node','tests/reflection_request.cjs'],cwd=Path(__file__).resolve().parents[1],text=True)
    request=notes.SaveNote.model_validate(json.loads(output))
    experiment=runner.create_experiment('판단 저장','local',test_cfg,'직접 입력',questions=['질문'])
    request.base_revision=0
    result=notes.save_note(experiment,request,request.author)
    assert result['note']['content']['decision']=='hold'
    assert result['note']['content']['expected_result']=='기존 예상'


def test_retrieval_preview_journey_and_optional_missing_metadata(lab_env, test_cfg):
    parsed=versions.create_parse(versions.ParseVersion(filename='sample_manual.pdf',parse=test_cfg.parse),'alice')
    chunked=versions.create_chunk(versions.ChunkVersion(source=parsed,chunking=test_cfg.chunking),'alice')
    found=versions.search(versions.VersionSearch(stage='chunking',source=chunked,question='용지',top_k=3),'alice',None)
    route=journey('retrieval','preview',found['history_id'],'alice')
    assert route['counts']['pages']==5 and route['counts']['top_k']==3 and route['counts']['chunks']>0
    assert [node['stage'] for node in route['lineage']]==['pdf','chunking','retrieval']
    assert result_journey(owner='bob',stage='retrieval',kind='preview',record_id=found['history_id'])['available']
    for owner,record_id in [('alice','missing'),('bob','missing')]:
        missing=result_journey(owner=owner,stage='retrieval',kind='preview',record_id=record_id)
        assert missing=={'available':False,'counts':{},'documents':[],'lineage':[],'current':None,'changes':[]}


def test_representative_page_skips_long_multisheet_contents(lab_env,test_cfg,monkeypatch):
    import pymupdf
    from app.learning import examples
    path=lab_env/'data'/'pdfs'/'contents_manual.pdf'
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40,40),'Printer manual cover')
        for i in range(14):
            page=pdf.new_page()
            for row in range(22):page.insert_text((40,40+row*25),f'Printer chapter {row} ........................................ {200+row}')
        page=pdf.new_page()
        page.insert_text((40,40),'Home > Supplies > Toner')
        for row in range(8):page.insert_text((40,80+row*25),'Replace the toner cartridge. Open the rear cover and remove jammed paper.')
        pdf.set_toc([[1,'Contents',2],[1,'Toner replacement',16]])
        pdf.save(path)
    assert examples.is_contents_page('Global network\n........... 401\nBrother Web\n........... 402\nPrinting\n........... 403')
    assert examples.representative_page(path)==16
    monkeypatch.setattr(examples,'baseline_config',lambda:test_cfg)
    value=examples.compare(examples.ExampleRequest(stage='chunking',filename=path.name,current=test_cfg.chunking.model_dump(),changed=test_cfg.chunking.model_dump()),'alice')
    assert value['source']['page']==16
    assert value['current']['count']>0 and value['current']['rows']==value['changed']['rows']
    assert '지금 설정으로' in value['summary'] and '0개 → 0개' not in value['summary']


def test_trace_counts_follow_used_index_and_explain_other_levels(lab_env,test_cfg,monkeypatch):
    from app.learning import traces
    from app.storage import db
    from app.storage.artifacts import write_json
    from app.storage.models import IndexVersionRecord
    cfg=test_cfg.model_dump()
    cfg['retrieval'][0]['retrievers'][0]['params']['index']='used'
    db.add(IndexVersionRecord(index_version='used-index',created_at='2026-11-26',created_by='alice',dataset_version='d',pipeline=cfg,chunk_count=12,embedding_dim=16,status='ready'))
    write_json('indexes/used-index/manifest.json',{'documents':['sample_manual.pdf'],'indexes':{'used':{'n':8},'other':{'n':4}}})
    monkeypatch.setattr(traces,'view',lambda *args:{'index_version':'used-index','config':cfg})
    value=journey('retrieval','index','',owner='alice',trace_id='trace')
    assert value['counts']['chunks']==12 and value['counts']['vectors']==8
    assert '12개 중' in value['count_note'] and '8개' in value['count_note']


def test_remote_identity_requires_a_valid_key_and_reports_its_expiry(lab_env):
    import pytest
    from fastapi import FastAPI,HTTPException,Response
    from starlette.requests import Request
    from sqlalchemy import update
    from app.api.deps import browser_access
    from app.api.routes.remote_sync import key_identity
    from app.storage import api_keys,db
    from app.storage.models import ApiKey
    def request(key=None):
        return Request({'type':'http','method':'GET','app':FastAPI(),'path':'/api/remote-sync/identity','headers':[(b'authorization',('Bearer '+key).encode())] if key else []})
    issued=api_keys.issue('alice')
    valid=request(issued['key']);browser_access(valid)
    result=key_identity(valid,Response())
    assert result['connected'] and result['nickname'] and result['expires_at']==issued['expires_at']
    assert issued['key'] not in str(result)
    with pytest.raises(HTTPException) as missing:key_identity(request(),Response())
    assert missing.value.status_code==401
    db.execute(update(ApiKey).where(ApiKey.owner=='alice').values(expires_at='2000-01-01T00:00:00+00:00'))
    with pytest.raises(HTTPException) as expired:browser_access(request(issued['key']))
    assert expired.value.status_code==401


def test_remote_connection_uses_saved_key_without_echo_and_prefers_selected_result(lab_env,monkeypatch):
    import httpx
    from app.api.routes.remote_sync import result_link,test_connection
    from app.remote_sync import client
    key='rlab_connection-test-secret'
    client.save('alice','https://remote.example.test','내 장비',key)
    original=httpx.Client
    def handler(request):
        assert request.url.path=='/api/remote-sync/identity'
        assert request.headers['Authorization']=='Bearer '+key
        return httpx.Response(200,json={'connected':True,'nickname':'원격 수달','expires_at':'2026-12-26T00:00:00+00:00','unexpected':key})
    monkeypatch.setattr(httpx,'Client',lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs))
    result=test_connection('alice')
    assert result['nickname']=='원격 수달' and key not in str(result)
    assert result['remote_url']=='https://remote.example.test'
    link=result_link(result['remote_url'],[{'kind':'experiment','target_id':'other','original_id':'parent'},{'kind':'index','target_id':'mapped','original_id':'selected'}],['embedding:selected'])
    assert link=='https://remote.example.test/embedding?version=mapped&kind=index'


def test_imported_catalog_carries_visible_origin_without_extra_requests(lab_env,test_cfg,set_env):
    from app.remote_sync import bundle,service
    from app.experiments import embedding_catalog
    from app.workers.worker import run_next
    parsed=versions.create_parse(versions.ParseVersion(filename='sample_manual.pdf',parse=test_cfg.parse),'local')
    chunked=versions.create_chunk(versions.ChunkVersion(source=parsed,chunking=test_cfg.chunking),'local')
    embedded=versions.create_embedding(versions.EmbedVersion(source=chunked,embed=test_cfg.indexes[0].embedder),'local',None)
    path=lab_env/'origin.zip'
    bundle.export_bundle([f"embedding:{embedded['record_id']}"],'local',path,'테스트 장비')
    set_env(RAG_DB_PATH=str(lab_env/'remote'/'lab.sqlite3'),RAG_ARTIFACT_DIR=str(lab_env/'remote'/'artifacts'))
    service.queue_import(path,'alice')
    assert run_next()
    rows=embedding_catalog.catalog_records('alice')
    assert len(rows)==1 and rows[0]['provenance']['device']=='테스트 장비'
    assert rows[0]['provenance']['uploader']=='alice'
    assert embedding_catalog.catalog_records('bob')[0]['record_id'] == rows[0]['record_id']


def test_zero_new_items_have_a_remote_link_and_cannot_upload(lab_env,test_cfg,monkeypatch):
    import pytest
    from fastapi import HTTPException
    from app.api.routes import remote_sync
    parsed=versions.create_parse(versions.ParseVersion(filename='sample_manual.pdf',parse=test_cfg.parse),'alice')
    class Remote:
        url='https://remote.example.test'
        def check(self,manifest):
            return {'ok':True,'create':[],'skip':[{'kind':item.kind,'original_id':item.original_id,'target_id':'mapped','key':item.key} for item in manifest.items]}
        def upload(self,path):raise AssertionError('nothing new must not upload bytes')
    monkeypatch.setattr(remote_sync.client,'connection',lambda owner:Remote())
    monkeypatch.setattr(remote_sync.client,'settings',lambda owner:{'device':'내 장비'})
    checked=remote_sync.check(remote_sync.Selection(items=[f"parsing:{parsed['record_id']}"]),'alice')
    assert checked['result_link']=='https://remote.example.test/pdf?version=mapped&kind=version'
    with pytest.raises(HTTPException) as nothing:remote_sync.push(checked['push_id'],'alice')
    assert nothing.value.status_code==422 and '모두 있어요' in nothing.value.detail
