from types import SimpleNamespace
import pytest
import pymupdf
from pydantic import ValidationError
from app.learning import examples
from app.schemas.models import Document, DocumentPage


def sample():
    doc=Document(document_id='d',source_file='manual.pdf',title='매뉴얼',page_count=3,sha256='a'*64)
    page=DocumentPage(document_id='d',source_file='manual.pdf',pdf_page=2,printed_page='1',section_title='토너 교체',section_path=['소모품','토너 교체'],breadcrumb=['Home','소모품'],text=('토너 카트리지를 교체해요. 드럼에서 용지가 걸리면 덮개를 열어요.\n'*25),raw_text='Home > 소모품\n토너 교체')
    return doc,page


def chunks(size,overlap=0,first='split_pages'):
    return {'skip_front_matter':False,'levels':[{'name':'chunk','steps':[{'op':first},{'op':'fixed','params':{'size':size,'overlap':overlap}}]}]}


def test_size_and_overlap_use_actual_boundaries(test_cfg):
    doc,page=sample()
    a,b=examples.local_compare('chunking',chunks(200),chunks(100,20),doc,page,test_cfg,'토너')
    assert b['count']>a['count']
    assert b['rows'][1]['char_start'] < b['rows'][0]['char_end']
    assert b['rows'][1]['overlap_text']


@pytest.mark.parametrize('first',['split_pages','split_sections'])
def test_chunk_boundary_operators(first,test_cfg):
    doc,page=sample()
    result=examples.chunk_sample(doc,page,test_cfg,chunks(100,first=first))
    assert result['rows'] and result['rows'][0]['pdf_pages']==[2]


def ranked():
    return [{'chunk_id':str(i),'document_id':'d','source_file':'manual.pdf','pdf_pages':[2],'printed_pages':['1'],'section_title':'토너','text':f'토너 교체 방법 {i}','score':1/(i+1)} for i in range(12)]


@pytest.mark.parametrize('stage',['dense','bm25','retrieval'])
def test_topk_moves_cutoff(stage,test_cfg):
    doc,page=sample()
    a,b=examples.local_compare(stage,{'top_k':3},{'top_k':8},doc,page,test_cfg,'토너',ranked())
    assert sum(row['included'] for row in a['rows'])==3
    assert sum(row['included'] for row in b['rows'])==8
    assert a['rows'][0]['chunk_id']==b['rows'][0]['chunk_id']


def test_context_count_and_token_budget(test_cfg):
    doc,page=sample()
    a,b=examples.local_compare('context',{'op':'budget','params':{'top_k':8,'max_tokens':100}}, {'op':'budget','params':{'top_k':2,'max_tokens':5}},doc,page,test_cfg,'토너',ranked())
    assert b['count']<a['count']
    assert any(not row['included'] and row['reason'] for row in b['rows'])


def test_prompt_template_is_real_rendering(test_cfg):
    doc,page=sample()
    a,b=examples.local_compare('prompt',{'op':'custom','params':{'system':'근거로 답해요','user_template':'{question}\n{context}'}},{'op':'custom','params':{'system':'쪽수를 붙여 답해요','user_template':'질문: {question}\n근거: {context}'}},doc,page,test_cfg,'토너 교체',ranked())
    assert '토너 교체' in a['text'] and '[C1]' in b['text']
    assert a['text']!=b['text']


def test_actual_table_and_breadcrumb_options(tmp_path,monkeypatch,test_cfg):
    path=tmp_path/'manual.pdf'
    with pymupdf.open() as pdf:
        pdf.new_page()
        page=pdf.new_page()
        page.insert_text((30,30),'Home > Supplies > Toner')
        page.insert_text((30,80),'Toner replacement instructions for the office printer. '*4)
        for y in [150,180,210]: page.draw_line((30,y),(330,y))
        for x in [30,180,330]: page.draw_line((x,150),(x,210))
        page.insert_text((40,170),'Part'); page.insert_text((190,170),'Amount')
        page.insert_text((40,200),'Toner'); page.insert_text((190,200),'1')
        pdf.save(path)
    _,flat=examples.parse_page(path,2,{'op':'pymupdf','params':{'extract_tables':False,'strip_breadcrumb':False}})
    _,table=examples.parse_page(path,2,{'op':'pymupdf','params':{'extract_tables':True,'strip_breadcrumb':True}})
    assert not flat.tables and table.tables
    assert '|' in table.tables[0].markdown
    assert 'Home >' in flat.text and 'Home >' not in table.text


@pytest.mark.parametrize('op',['pymupdf','pdfplumber'])
def test_actual_reading_methods(op,tmp_path):
    path=tmp_path/'manual.pdf'
    with pymupdf.open() as pdf:
        page=pdf.new_page(); page.insert_text((40,60),'Toner cartridge replacement.'); pdf.save(path)
    _,page=examples.parse_page(path,1,{'op':op,'params':{}})
    assert 'Toner' in page.text


@pytest.mark.parametrize('stage',['embed','generation','rerank','query_embedding'])
def test_costly_examples_never_run_automatically(stage,monkeypatch,test_cfg):
    doc,page=sample()
    monkeypatch.setattr(examples,'source',lambda *args:(None,SimpleNamespace(name='manual.pdf',stat=lambda:SimpleNamespace(st_mtime_ns=1)),2,test_cfg,'토너'))
    monkeypatch.setattr(examples,'parse_page',lambda *args:(doc,page))
    monkeypatch.setattr(examples,'read_cached',lambda *args:None)
    monkeypatch.setattr(examples,'saved',lambda *args:None)
    result=examples.compare(examples.ExampleRequest(stage=stage,current={'op':'mock' if stage=='generation' else 'hash','params':{}},changed={'op':'mock' if stage=='generation' else 'hash','params':{}}),'learner')
    assert result['requires_execution']


def test_request_limits_and_paid_confirmation():
    with pytest.raises(ValidationError): examples.ExampleRequest(stage='parse',question='x'*2001)
    with pytest.raises(ValidationError): examples.ExampleRequest(stage='parse',changed={'x':'y'*49000})
    with pytest.raises(ValidationError): examples.ExampleRequest(stage='arbitrary')


def test_fusion_weights_change_order_without_embedding_call():
    from app import operators
    from app.schemas.models import SearchResult
    rows=[SearchResult.model_validate({**row,'pdf_page':2,'rank':i+1,'retrieval_method':'example'}) for i,row in enumerate(ranked()[:2])]
    lists={'dense':rows,'bm25':list(reversed(rows))}
    op=operators.get('fuse','rrf')
    a=op.fn(lists,op.parse({}),SimpleNamespace(weights={'dense':1,'bm25':0},top_k=2,note={}))
    b=op.fn(lists,op.parse({}),SimpleNamespace(weights={'dense':0,'bm25':1},top_k=2,note={}))
    assert a[0].chunk_id!=b[0].chunk_id


@pytest.mark.parametrize('stage',['rerank','generation'])
def test_stored_before_after_examples_are_preferred(stage,lab_env,monkeypatch,test_cfg):
    doc,page=sample()
    work={'work_id':'work','question':'토너','state':{'source_files':['manual.pdf'],'outputs':{},'configs':{}}}
    current={'step':None} if stage=='rerank' else {'op':'openai','params':{'model':'prior','temperature':0}}
    changed={'step':{'op':'rerank'}} if stage=='rerank' else {'op':'openai','params':{'model':'other','temperature':1}}
    records=[{'config':current,'inputs':{'query':'q'},'summary':{'answer':'전에 받은 답'},'payload':{'rows':ranked()[:2]}}, {'config':changed,'inputs':{'query':'q'},'summary':{'answer':'다른 모델에서 받은 답'},'payload':{'rows':list(reversed(ranked()[:2]))}}]
    monkeypatch.setattr(examples,'source',lambda *args:(work,SimpleNamespace(name='manual.pdf',stat=lambda:SimpleNamespace(st_mtime_ns=1)),2,test_cfg,'토너'))
    monkeypatch.setattr(examples,'parse_page',lambda *args:(doc,page))
    monkeypatch.setattr(examples.db,'rows',lambda *args:records)
    monkeypatch.setattr(examples.records,'read_output',lambda *args,**kwargs:{'payload':{'query':{'raw_question':'토너'}}})
    monkeypatch.setattr(examples.steps,'preview_stage',lambda *args:pytest.fail('stored examples must avoid execution'))
    result=examples.compare(examples.ExampleRequest(stage=stage,current=current,changed=changed),'learner')
    assert not result['requires_execution'] and result['current']['stored'] and result['changed']['stored']
    assert result['current']['rows'][0]['chunk_id']!=result['changed']['rows'][0]['chunk_id']
    # source() is stubbed to the authorized work and saved() is exercised for real.


@pytest.mark.parametrize('text',['상표 및 저작권 안내 Brother는 등록상표예요.','Copyright 2026 Brother. All rights reserved.','법적 고지 및 면책 조항'])
def test_legal_notices_are_not_representative_bodies(text):
    assert examples.is_legal_page(text)
