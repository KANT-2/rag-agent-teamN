import json
from unittest.mock import patch
from app.records.paging import page_jsonl


def test_sequential_readers_share_bom_and_blank_line_handling(tmp_path, monkeypatch):
    from app.records import store
    from app.records.files import read_jsonl_page

    path = tmp_path / "rows.jsonl"
    path.write_text('\ufeff\n{"n": 1}\n\u3000\n\ufeff{"n": 2}\n', encoding="utf-8")
    record = {"record_id": "test", "manifest": {"files": {path.name: {}}}}
    monkeypatch.setattr(store, "file_path", lambda record_id, name: path)
    assert list(store.iter_rows(record, path.name)) == store.all_rows("test", path.name) == [{"n": 1}, {"n": 2}]
    assert read_jsonl_page(path, 1, 1) == [{"n": 2}]


def test_random_pages_only_parse_requested_rows_and_keep_unicode(tmp_path):
    path=tmp_path/'immutable.jsonl'
    path.write_text('\n'.join(json.dumps({'question_id':f'q{i:03}','text':f'한글 근거 {i}'}) for i in range(73)),encoding='utf-8')
    original=json.loads
    with patch('app.records.paging.json.loads',wraps=original) as load:
        first=page_jsonl(path,0,20)
        middle=page_jsonl(path,40,20)
        last=page_jsonl(path,60,20)
        empty=page_jsonl(path,80,20)
        assert load.call_count==53
    assert first['total']==middle['total']==last['total']==73
    assert middle['items'][0]['question_id']=='q040'
    assert last['items'][-1]['text']=='한글 근거 72'
    assert empty['items']==[] and empty['total']==73


def test_search_and_level_offsets_are_reused_and_question_ids_extend_matches(tmp_path):
    path=tmp_path/'rows.jsonl'
    rows=[{'question_id':f'q{i}','text':'증거' if i%2 else '다른 내용','level':'chunk' if i<60 else 'window'} for i in range(73)]
    path.write_text('\n\n'.join(json.dumps(row,ensure_ascii=False) for row in rows),encoding='utf-8')
    original=json.loads
    first=page_jsonl(path,0,10,query='증거',level='chunk',extra_question_ids=('q0',))
    with patch('app.records.paging.json.loads',wraps=original) as load:
        next_page=page_jsonl(path,10,10,query='증거',level='chunk',extra_question_ids=('q0',))
        assert load.call_count==10
    assert first['total']==next_page['total']==31
    assert first['items'][0]['question_id']=='q0'
    assert set(r['question_id'] for r in first['items']).isdisjoint(r['question_id'] for r in next_page['items'])
    assert page_jsonl(path,0,5,query='없는 단어')['total']==0
    assert page_jsonl(path,0,30,level='window')['total']==13
