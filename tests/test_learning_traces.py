from app.learning import traces
import pytest
from app.learning.traces import diagnose,gold_for,matches_gold,summarize

GOLD=[{'source_file':'manual.pdf','pdf_page':212}]
HIT={'chunk_id':'a','source_file':'manual.pdf','pdf_pages':[212],'rank':18,'text':'정답 근거'}

def stations(missing=None):
    return [{'kind':key,'stage_id':key,'rows':[] if key==missing else [HIT], 'recorded':True} for key in ['dense','bm25','fusion','rerank','context','validation']]


@pytest.mark.parametrize('missing',['fusion','rerank','context','validation'])
def test_first_loss_at_each_stage(missing):
    trail=stations()
    found=False
    for station in trail:
        if station['kind']==missing:found=True
        if found:station['rows']=[]
    result=diagnose(trail,GOLD)
    assert result['first_failure']==missing
    assert '212' in result['message'] and result['option']


def test_one_search_branch_can_rescue_the_other():
    assert diagnose(stations('dense'),GOLD)['first_failure'] is None
    assert diagnose(stations('bm25'),GOLD)['first_failure'] is None
    trail=stations()
    for station in trail:station['rows']=[]
    assert diagnose(trail,GOLD)['first_failure']=='dense'


def test_wrong_document_and_ambiguous_range_never_count_as_exact_citation():
    assert not matches_gold({**HIT,'source_file':'another.pdf'},GOLD)
    assert not matches_gold({**HIT,'pdf_pages':[211,212,213]},GOLD,True)
    assert matches_gold({**HIT,'pdf_page':212,'pdf_pages':[211,212]},GOLD,True)


def test_summary_answer_citations_verdict_and_seconds():
    case={'question':'토너 교체','gold_source_file':'manual.pdf','gold_pdf_pages':[212]}
    result={'total_ms':3700,'generation':{'answer':'토너를 교체해요 [C1]'},'validation':{'status':'valid','citations':[{**HIT,'pdf_page':212,'exists_in_context':True}]}}
    summary=summarize([],result,'토너 교체',[case])
    assert '토너를 교체' in summary['answer'] and summary['gold_used'] is True
    assert summary['seconds']==3.7 and summary['citations'][0]['pdf_page']==212
    result['validation']['citations']=[{**HIT,'pdf_pages':[211,212]}]
    assert summarize([],result,'토너 교체',[case])['gold_used'] is None


def test_unknown_gold_and_conflicting_sets():
    assert gold_for('Q',[{'question':'Q','gold_source_file':'a.pdf','gold_pdf_pages':[1]},{'question':'Q','gold_source_file':'b.pdf','gold_pdf_pages':[2]}])==([],True)
    assert diagnose(stations(),[])['first_failure'] is None


@pytest.mark.parametrize('key',['mmr','expand_parent','expand_section','expand_neighbors'])
def test_expansion_and_diversity_losses_are_not_skipped(key):
    stations=[{'kind':'dense','rows':[HIT],'recorded':True},{'kind':'fusion','rows':[HIT],'recorded':True},{'kind':key,'rows':[],'recorded':True}]
    assert diagnose(stations,GOLD)['first_failure']==key


def test_summary_keeps_error_and_does_not_grade_search_only():
    summary=summarize([{'stage_name':'dense_retrieval','output':{'results':[HIT]},'duration_ms':20,'error_message':'fixture timeout'}],{},'Q',[{'question':'Q','gold_source_file':'manual.pdf','gold_pdf_pages':[212]}])
    assert summary['error']=='fixture timeout' and summary['gold_used'] is None
    assert '보류' in summary['verdict']


@pytest.mark.parametrize(('name','output','expected'), [
    ('query_processing',{'normalized':'토너 교체'},'정리한 질문 5자'),
    ('query_processing',{'query_tokens':['토너','교체','방법']},'검색어 3개'),
    ('query_embedding',{'dim':384,'head':[.1]*12},'숫자 384개'),
    ('embedding',{'dim':1536},'숫자 1,536개씩 변환'),
    ('prompt_construction',{'messages':[{'content':'abc'},{'content':'de'}]},'지시문 2개 · 5자'),
    ('llm_generation',{'answer':'답이에요'},'답 4자'),
    ('citation_validation',{'citations':[{},{}]},'인용 2개 확인'),
    ('dense_retrieval',{'results':[]},'후보 0개'),
    ('pdf_parsing',{'document':{'page_count':12}},'문서 12쪽'),
    ('unknown',{},None),
])
def test_station_summaries_are_based_on_actual_outputs(name,output,expected):
    assert traces.station_summary({'stage_name':name,'output':output},[]) == expected


def test_query_vector_summary_reference_is_kept():
    assert traces.station_summary({'stage_name':'query_embedding','output':{},'output_reference':{'summary':{'dim':384}}},[])=='숫자 384개'
