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
    assert result[0]['grade']=='아주 비슷해요'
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
