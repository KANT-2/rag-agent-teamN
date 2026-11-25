def test_answer_preview_uses_validation_from_same_generation(monkeypatch):
    from app.experiments.workbench import results
    calls = []
    def read(attempt, **kwargs):
        calls.append(attempt)
        if attempt == 'question':
            return {'payload': {'query': {'raw_question': '질문'}}}
        return {'payload': {'rows': [{'chunk_id':'c1','source_file':'sample.pdf','pdf_pages':[2]}]}}
    monkeypatch.setattr(results, 'read_output', read)
    monkeypatch.setattr(results.db, 'row', lambda statement: {'payload': {'rows': [{'chunk_id':'c1','label':'C1','pdf_page':2}]}})
    record = {'work_id':'w','attempt_id':'answer-1','payload':{'answer':'답 [C1]'},'summary':{'answer':'답 [C1]'}}
    result = results.result_page(record,'generation',{'query':'question','context':'context'},0,8,preview=True,pdf_page=None)
    assert result['question'] == '질문'
    assert result['citations'] == [{'chunk_id':'c1','source_file':'sample.pdf','pdf_pages':[2],'label':'C1','pdf_page':2}]
    assert calls == ['question','context']
