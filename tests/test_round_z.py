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
    for owner,record_id in [('alice','missing'),('bob',found['history_id'])]:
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
