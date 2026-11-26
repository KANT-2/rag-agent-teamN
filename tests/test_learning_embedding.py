from types import SimpleNamespace
import numpy as np
import pytest
from app.config import Step
from app.learning import embedding


def test_pca_shape_determinism_and_query_projection():
    data=np.array([[1,2,3],[2,4,6],[3,6,9]],float)
    result=embedding.pca(data)
    assert np.asarray(result['points']).shape==(3,2)
    assert np.allclose(result['points'],embedding.pca(data)['points'])
    assert np.allclose((data-np.array(result['mean']))@np.array(result['axes']).T,result['points'])
    assert np.linalg.norm(np.asarray(result['points'])[:,1])<1e-5


@pytest.mark.parametrize('data',[np.zeros((1,3)),np.zeros((0,3)),np.ones((3,1))])
def test_pca_degenerate(data):
    assert np.asarray(embedding.pca(data)['points']).shape==(len(data),2) if len(data) else embedding.pca(data)['points']==[]


def test_pca_bounds():
    with pytest.raises(ValueError):embedding.pca(np.zeros((2001,2)))
    with pytest.raises(ValueError):embedding.pca(np.array([[float('nan'),0]]))


def test_neighbours_use_original_dimension_and_exclude_self():
    vectors=np.array([[1,0],[.9,.1],[0,1],[-1,0]])
    result=embedding.neighbours(vectors,vectors[0],3,0)
    assert [row['position'] for row in result]==[1,2,3]
    assert result[0]['percentile'] > result[-1]['percentile']
    assert result[-1]['similarity']==-1


def test_terms_are_actual_corpus_terms_and_bounded():
    terms=embedding.vocabulary(['토너 드럼 용지 걸림 무선 LAN 팩스 해상도']*50)
    assert '토너' in terms and '용지 걸림' in terms
    assert len(terms)<=300 and '카트리지' not in terms


def mock_index(monkeypatch,step):
    texts=['토너 카트리지 교체','드럼 교체','용지 걸림','무선 LAN 설정']
    info=SimpleNamespace(name='chunk',embedder=step,texts=texts,chunk_ids=['a','b','c','d'])
    monkeypatch.setattr(embedding,'index_data',lambda *args:(SimpleNamespace(index_version='test-index'),info,[],np.zeros((0,4))))


def test_word_cache_reuses_exact_model_and_confirmation(lab_env,monkeypatch):
    step=Step(op='openai',params={'model':'text-embedding-3-small','dim':4})
    mock_index(monkeypatch,step)
    calls=[]
    class Model:
        def embed_passages(self,texts): calls.append(list(texts)); return np.ones((len(texts),4))
    monkeypatch.setattr(embedding,'get_embedder',lambda op,params,**kwargs:(calls.append((op,params)) or Model()))
    first=embedding.word_view('iv','learner')
    assert first['requires_confirmation'] and not calls
    assert first['estimate']['usd']>0
    done=embedding.word_view('iv','learner',confirmed=True,key='dummy')
    count=len(calls)
    again=embedding.word_view('iv','learner',query=done['terms'][0])
    assert len(calls)==count and not again['requires_confirmation']
    assert calls[0][0]=='openai' and calls[0][1]==step.params
    unknown=embedding.word_view('iv','learner',query='새로 입력한 단어')
    assert unknown['requires_confirmation'] and len(calls)==count


def test_question_no_consent_no_openai(lab_env,monkeypatch):
    monkeypatch.setattr(embedding,'get_embedder',lambda *args,**kwargs:pytest.fail('unconfirmed provider call'))
    assert embedding.same_model_vector(Step(op='openai',params={'model':'test'}),'토너','learner','iv',False) is None


@pytest.mark.parametrize(('raw','expected'), [('토너를','토너'),('드럼에서','드럼'),('카트리지으로','카트리지'),('해상도는','해상도'),('해상도','해상도'),('LAN을','LAN'),('MFC-L2800DW','MFC-L2800DW')])
def test_content_word_strips_particles_without_destroying_nouns(raw, expected):
    assert embedding.content_word(raw) == expected


@pytest.mark.parametrize('word', ['다음','가능한','추가','사용하여','사용하는','합니다','경우','위해','해당','아래','위','것','을','the','1234'])
def test_vocabulary_omits_function_words_and_endings(word):
    assert embedding.content_word(word) is None


def test_vocabulary_keeps_manual_terms_and_does_not_bridge_stopwords():
    terms = embedding.vocabulary(['토너 카트리지를 교체합니다. 용지 걸림 무선 LAN 드럼 유닛 해상도 MFC-L2800DW'] * 4)
    assert {'토너 카트리지','용지 걸림','무선 LAN','드럼 유닛','해상도','MFC-L2800DW'} <= set(terms)
    assert not {'토너를','카트리지를','교체합니다','다음'} & set(terms)
    assert '토너 드럼' not in embedding.vocabulary(['토너 다음 드럼'] * 4)


def test_relative_grades_are_model_baseline_invariant_and_ties_are_neutral():
    scores = np.r_[np.linspace(.1,.3,299), .9]
    grades = embedding.relative_grades(scores)
    shifted = embedding.relative_grades(scores * .02 + .91)
    assert [row['percentile'] for row in grades] == [row['percentile'] for row in shifted]
    assert grades[0]['grade']=='실제 뜻은 멀 수 있어요'
    assert grades[-1]['grade'] == '아주 가까운 편이에요'
    assert grades[-1]['percentile'] > 99
    assert all(row['grade'] == '차이가 크지 않아요' and row['percentile'] == 50 for row in embedding.relative_grades([.919]*300))
    with pytest.raises(ValueError): embedding.relative_grades([float('nan')])


def test_same_model_prefix_paths_for_questions_and_words(lab_env, monkeypatch):
    step = Step(op='sentence_transformers', params={'model':'e5','query_prefix':'query: ','passage_prefix':'passage: '})
    mock_index(monkeypatch, step)
    calls=[]
    class Model:
        def embed_passages(self,texts):
            calls.append(('passage: ',texts)); return np.ones((len(texts),4))
        def embed_query(self,text):
            calls.append(('query: ',text)); return np.ones(4)
    def get(op,params,**kw):
        assert params==step.params
        return Model()
    monkeypatch.setattr(embedding,'get_embedder',get)
    embedding.word_view('iv','learner',query='팩스 해상도')
    embedding.same_model_vector(step,'용지 걸림','learner','iv',False)
    assert calls[0][0] == calls[1][0] == 'passage: '
    assert calls[-1][0] == 'query: '


@pytest.mark.parametrize('prefix',['중인','제품','제품은','사용하는','진행중인','위의','아래의','home','brother'])
def test_compounds_do_not_begin_with_function_words_or_generic_subjects(prefix):
    terms=embedding.vocabulary([f'{prefix} 팩스 {prefix} 무선 LAN']*10)
    assert f'{prefix} 팩스' not in terms and f'{prefix} 무선' not in terms
    assert '팩스' in terms and '무선 LAN' in terms


def test_rare_printer_terms_survive_the_300_limit_and_the_old_window():
    texts=[f'내용어{i} 내용어{i}' for i in range(2100)]
    texts+=['토너 카트리지를 꺼내요. 드럼 장치를 교체해요. 용지 걸림 TS-05 [인쇄 품질]']
    result=embedding.vocabulary_details(texts)
    assert len(result['terms'])==300
    assert {'토너','토너 카트리지','카트리지','드럼','드럼 장치','용지 걸림','TS-05','인쇄 품질'} <= set(result['terms'])
    assert result['audit']['domain']['토너']['first_2000_count']==0
    assert result['audit']['domain']['토너']['count']>0
    assert result['audit']['domain']['토너']['selected']
    assert result['audit']['domain']['토너']['frequency_rank']>300
    assert '드럼 유닛' not in result['terms'], 'absent terms must never be invented'


def test_domain_compounds_cross_pdf_line_breaks_without_inventing_words():
    result=embedding.vocabulary_details(['토너\n카트리지', '드럼\n장치'])
    assert {'토너 카트리지','드럼 장치'} <= set(result['terms'])
    assert '드럼 유닛' not in result['terms']

def test_low_cosine_is_not_called_very_close_even_at_top_percentile():
    grades=embedding.relative_grades(np.r_[np.linspace(.01,.1,299),.33])
    assert grades[-1]['percentile']>99
    assert grades[-1]['grade']=='실제 뜻은 멀 수 있어요'
    assert embedding.display_text('토너 ☒ 교체�')=='토너  교체'
