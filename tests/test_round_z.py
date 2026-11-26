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
