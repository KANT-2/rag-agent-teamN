import json
from unittest.mock import patch
from app.records import compare as comparing,store


def test_immutable_compare_snapshot_preserves_last_page_and_avoids_rescans(tmp_path):
    paths=[]
    for name in ('a','b'):
        path=tmp_path/f'{name}.jsonl'
        rows=[{'question_id':f'q{i:03}','repeat':0,'question':f'질문 {i}',
               'has_gold':True,'first_gold_rank':1,'retrieved':[{'chunk_id':f'{name}-{i}'}]} for i in range(590)]
        path.write_text('\n'.join(json.dumps(row,ensure_ascii=False) for row in rows))
        paths.append(str(path))
    first=comparing.file_question_changes(*paths)
    with patch('app.records.compare.json.loads',side_effect=AssertionError('cached snapshots must not rescan source rows')):
        again=comparing.file_question_changes(*paths)
    assert again['total']==first['common']==590
    assert again['changes'][580:][-1]['question_id']=='q589'
    assert again['counts']['retrieval_changed']==590 and not again['truncated']


def test_compare_marks_missing_settings_and_keeps_content_reference_changes(tmp_path,monkeypatch):
    base={'title':'실험','owner':'사람','dataset_name':'dev','dataset_version':'v1','config_hash':None,'commit_sha':None,'metrics':{}}
    records={key:{**base,'record_id':key} for key in ('a','b')}
    monkeypatch.setattr(store,'get_record',lambda key:records[key])
    monkeypatch.setattr('app.replays.store.graph',lambda record:None)
    monkeypatch.setattr(store,'file_path',lambda key,path:(_ for _ in ()).throw(store.NoResultFound()))
    monkeypatch.setattr(store,'config_text',lambda key:None)
    result=store.compare('a','b',offset=0,limit=20)
    assert result['config_available']=={'a':False,'b':False}
    assert result['questions']['changes']==[] and result['questions']['total']==0
    monkeypatch.setattr(store,'config_text',lambda key:f'parse:\n  params:\n    content_ref:\n      sha256: {key*64}\n')
    result=store.compare('a','b',offset=0,limit=20)
    assert result['config_available']=={'a':True,'b':True}
    assert result['config']['parse.params.content_ref.sha256']==['a'*64,'b'*64]
