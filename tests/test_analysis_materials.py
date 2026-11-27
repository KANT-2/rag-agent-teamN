"""Analysis views preserve measured subjects and let users inspect every committed item."""
import pytest
from app.records.report_views import _study_overview, object_view


def test_study_reports_measured_evidence_without_inventing_answer_accuracy():
    source={'all':{'scorable':8,'original':{'complete':3},'hybrid':{'complete':5}},
            'generated_answer_accuracy':None,'official_grading_per_item':False,
            'new_generation_calls':0}
    record={'manifest':{'metrics':{'n':10,'projected_fixed_30_tokens':100},
                        'files':{'files/wide_rerank_paired_report.json':{'bytes':300}}}}
    view=_study_overview(record,lambda path:source)
    assert view['comparisons'][0]['before']==3
    assert view['comparisons'][0]['after']==5
    assert view['comparisons'][0]['n']==8
    assert '필수 근거 충족' in view['comparisons'][0]['label']
    assert any('정답률은 측정되지' in value for value in view['limits'] if isinstance(value,str))
    assert any('공식 점수' in value for value in view['limits'] if isinstance(value,str))
    assert view['highlights'][1]['label']=='고정 30문항 예상 토큰'


def test_material_nodes_reach_all_rows_and_do_not_truncate_selected_content():
    text='원문'*6000
    data={'cases':[{'question':f'질문 {i}','answer':text if i==72 else '짧은 답변'} for i in range(73)]}
    page=object_view(data,'["cases"]',60,20)
    assert page['total']==73 and len(page['items'])==13
    assert page['items'][-1]['answer']==text
    leaf=object_view(data,'["cases",72,"answer"]',0,20)
    assert leaf['value']==text
    matching=object_view(data,'["cases"]',0,20,'질문 72')
    assert matching['total']==1 and matching['items'][0]['answer']==text


def test_material_object_keys_are_paged_and_searchable_without_silent_loss():
    data={f'항목{i}':{'full':[i]*80} for i in range(75)}
    page=object_view(data,'',60,20)
    assert page['total']==75 and len(page['entries'])==15
    assert page['entries'][-1]['key']=='항목74'
    found=object_view(data,'',0,20,'항목74')
    assert found['total']==1
    assert object_view(data,'["항목74","full"]',60,20)['items']==[74]*20
    with pytest.raises(ValueError):object_view(data,'["없는 키"]',0,20)
    with pytest.raises(ValueError):object_view(data,'{"bad":"path"}',0,20)


def test_long_text_is_requested_explicitly_and_remains_exact(tmp_path):
    import json
    from app.records.report_views import material_view
    text='저장된 실행 코드\n'*2000
    path=tmp_path/'script.json'
    path.write_text(json.dumps({'source':text},ensure_ascii=False))
    root=material_view(str(path),'',0,20)
    assert root['entries'][0]['type']=='text' and root['entries'][0]['value'] is None
    preview=material_view(str(path),'["source"]',0,20)
    assert len(preview['value'])==1600 and preview['text_length']==len(text)
    assert preview['complete'] is False
    complete=material_view(str(path),'["source"]',0,20,complete=True)
    assert complete['value']==text and complete['complete'] is True
