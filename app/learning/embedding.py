"""PCA, nearest neighbours and same-model vocabulary; no provider call without consent."""
from __future__ import annotations

from collections import Counter
import threading

import numpy as np
from sqlalchemy.exc import NoResultFound

from app.cancellation import checkpoint
from app.core.embedding.embedders import l2_normalize
from app.operators.embed_ops import get_embedder
from app.pipeline.index_store import _require_visible_index, load_index
from app.learning.common import MAX_ROWS, cache_file, digest, estimate, read_cached, words, write_cached

_LOCKS = [threading.Lock() for _ in range(32)]


def pca(vectors: np.ndarray) -> dict:
    matrix = np.asarray(vectors, dtype=np.float64)
    if matrix.ndim != 2 or len(matrix) > MAX_ROWS or not np.isfinite(matrix).all():
        raise ValueError('뜻 지도에는 유한한 벡터를 최대 2,000개까지 넣을 수 있어요.')
    mean = matrix.mean(axis=0) if len(matrix) else np.zeros(matrix.shape[1])
    centered = matrix - mean
    # eigendecomposition of the smaller Gram matrix avoids a full 2000x3072 SVD.
    if len(matrix) and centered.any():
        if len(matrix) < matrix.shape[1]:
            values, left = np.linalg.eigh(centered @ centered.T)
            take = np.argsort(values)[::-1][:2]
            axes = (left[:, take].T @ centered) / np.sqrt(np.maximum(values[take], 1e-12))[:, None]
        else:
            values, right = np.linalg.eigh(centered.T @ centered)
            axes = right[:, np.argsort(values)[::-1][:2]].T
        for axis in axes:
            if axis[np.argmax(np.abs(axis))] < 0:
                axis *= -1
    else:
        axes = np.zeros((min(2, matrix.shape[1]), matrix.shape[1]))
    axes = np.pad(axes, ((0, max(0, 2-len(axes))), (0, 0)))
    return {'points': (centered @ axes.T).tolist(), 'mean': mean.tolist(), 'axes': axes.tolist()}


def relative_grades(scores) -> list[dict]:
    """Compare with the full candidate distribution; ties share their midrank.

    Cosine baselines vary by model (notably e5). A high raw cosine alone never
    means a particularly close neighbour. A flat distribution has no distinction.
    """
    values = np.asarray(scores, dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all():
        raise ValueError('유한한 유사도 목록으로 비교해야 해요.')
    if not len(values):
        return []
    mean, deviation = float(values.mean()), float(values.std())
    ordered = np.sort(values)
    result = []
    for value in values:
        left, right = np.searchsorted(ordered, value, side='left'), np.searchsorted(ordered, value, side='right')
        percentile = 100 * (left + (right-left)/2) / len(values)
        z = (float(value)-mean)/deviation if deviation > 1e-10 else 0.0
        grade = ('아주 가까운 편이에요' if percentile >= 99 and z >= 2 else
                 '가까운 편이에요' if percentile >= 90 and z >= 1 else '차이가 크지 않아요')
        result.append({'grade': grade, 'percentile': round(float(percentile), 2), 'z_score': round(z, 3)})
    return result


def neighbours(vectors, query, count=5, exclude=None):
    matrix, query = np.asarray(vectors, dtype=float), np.asarray(query, dtype=float)
    if matrix.ndim != 2 or query.shape != (matrix.shape[1],) or not np.isfinite(query).all() or not np.isfinite(matrix).all():
        raise ValueError('같은 차원의 유한한 벡터로 비교해야 해요.')
    scores = np.clip(l2_normalize(matrix) @ l2_normalize(query), -1, 1)
    candidates = [i for i in range(len(matrix)) if i != exclude]
    grades = dict(zip(candidates, relative_grades(scores[candidates])))
    order = sorted(candidates, key=lambda i: (-scores[i], i))
    return [{'position': i, 'similarity': float(scores[i]), **grades[i]} for i in order[:count]]


# Versioned so older noisy vocabularies cannot silently survive in the cache.
VOCABULARY_VERSION = 2
_STOP = set("""다음 가능한 가능 추가 사용 경우 위해 해당 아래 위 대한 통해 이후 이전
있습니다 합니다 하세요 있는 없는 있음 없음 있습니다 없습니다 하십시오 하세요
합니다 됩니다 입니다 있습니다 것입니다 것 이것 그것 여기 저기 모든 각각 기타 또는
그리고 그러나 따라서 그러면 아니라 너무 매우 먼저 다시 함께 현재 때 경우 방법 절차
참조 참고 표시 설명 화면 버튼 항목 클릭 선택 확인 설정 누릅니다 누르십시오 누르세요
사용자 사용하여 사용하면 사용하려면 사용하기 사용되는 사용하는 사용하는지
하는 하기 하여 하면 하며 한다 하고 한 할 된 되는 되고 되면 되어 되지 않을 않습니다
않는 않을 있습니다 대해서 대하여 그러한 이러한 필요한 필요 가능한 맞는 다른 같은
문서 페이지 자세한 자세히 문제 해결 인쇄할 인쇄하기 장 수 개 및 을 를 은 는 이 가
the and for with from this that you your can then click press select page use using
not are is to of or on in it as at by be an a if do does should will more how next
""".split())
# Strip grammatical tails, longest first. Keep at least two characters of a noun.
_TAILS = sorted(set("""으로부터 에서부터 에게서 까지는 으로는 에서는 에게는 으로도 에서도
합니다 됩니다 입니다 하십시오 하세요 했습니다 었습니다 았습니다 이라는 라는 이므로
이라면 으려면 하려면 하는지 하기 하여 하는 하던 하며 하면 하고 하거나 하게 하도록
들을 들은 들이 들의 들을 들과 들로 에서 으로 에게 까지 부터 처럼 보다 마다
을 를 은 는 이 가 에 의 와 과 도 만 로 한 할 된""".split()), key=lambda tail: (-len(tail), tail))


_NOUNS = set('해상도 농도 속도 온도 강도 전원 토너 카트리지 드럼 걸림 용지 무선 유선 팩스 유닛 인쇄 스캔 컬러 레이저 대기열 트레이 스캐너 크기 모드 코드 컴퓨터 주소 양면 오류'.split())


def content_word(token: str) -> str | None:
    import re
    token = token.lower()
    if not 2 <= len(token) <= 32 or token.isdigit() or token in _STOP:
        return None
    # Preserve noun endings such as 해상도 while stripping particles from 해상도는.
    for _ in range(2):
        if token in _NOUNS:
            break
        tail = next((tail for tail in _TAILS if token.endswith(tail) and len(token)-len(tail) >= 2), None)
        if tail is None:
            break
        token = token[:-len(tail)]
    # Model names and protocol abbreviations retain their meaningful digits.
    if re.search('[a-z]', token):
        if any(char.isdigit() for char in token) or token in {'lan','wlan','usb','ssid','dpi','wpa','wifi','wi-fi'}:
            return token.upper()
        return None if token in _STOP or len(token) < 3 else token
    if token in _STOP or len(token) < 2 or token.endswith(('습니다','십시오','세요','니다','으며','으면','면서','적인')):
        return None
    return token


def vocabulary(texts: list[str], limit=300) -> list[str]:
    import re
    frequencies = Counter()
    compounds = Counter()
    for text in texts:
        # Keep gaps left by function words: do not invent phrases across them.
        for line in text.splitlines():
            tokens = [content_word(token) for token in re.findall(r'[가-힣A-Za-z0-9]+(?:[-][A-Za-z0-9]+)*', line)]
            frequencies.update(token for token in tokens if token)
            compounds.update(' '.join((left, right)) for left, right in zip(tokens, tokens[1:]) if left and right and left != right)
    candidates = {**frequencies, **{term: count for term, count in compounds.items() if count >= 2 or
                  re.search(r'(토너|드럼|용지|무선|유선|팩스|인쇄|스캔|네트워크|LAN|USB)', term)}}
    ranked = sorted(candidates, key=lambda term: (-candidates[term] * (1.6 if ' ' in term else 1), term))
    return ranked[:max(0,min(limit,300))]


def index_data(version: str | None, owner: str, name: str | None = None, source_kind=None, record_id=None):
    if not version:
        from app.experiments import embedding_catalog, data_versions, lab_history
        from app.pipeline.index_store import LoadedIndex, IndexInfo
        from app.config import Step
        record=next((row for row in embedding_catalog.catalog_records(owner,record_id) if row['kind']==source_kind and row['status']=='done'),None) if record_id else None
        if record is None:
            raise NoResultFound('내가 볼 수 있는 변환 결과를 선택해 주세요.')
        if source_kind!='version':
            metadata=next((row for row in embedding_catalog._index_metadata(owner,record_id) if row['kind']==source_kind),None)
            if not metadata: raise NoResultFound('검색 색인을 찾을 수 없어요.')
            return index_data(metadata['index_version'],owner,name)
        saved=lab_history.saved_output('embedding',owner,record_id,version=True)
        matrix,units=data_versions._version_vectors(saved,owner)
        info=IndexInfo('saved',record.get('level') or 'chunk',Step.model_validate(record['embed']),Step(op='body'),
                       [unit.chunk_id for unit in units],[unit.text for unit in units],list(range(len(units))))
        idx=LoadedIndex('saved-'+record_id,units,{unit.chunk_id:unit for unit in units},{},{info.level:None},{'saved':info},[])
        positions=np.linspace(0,len(units)-1,min(MAX_ROWS,len(units)),dtype=int) if units else []
        pairs=[(units[i].chunk_id,int(i)) for i in positions]
        # Use the same tokenizer as the standalone local comparison below.
        from app.core.retrieval.bm25 import BM25Index
        from app.core.retrieval.tokenizer import tokenize_many
        idx.bm25=lambda *args,**kwargs: BM25Index(info.chunk_ids,tokenize_many(info.texts))
        return idx,info,pairs,matrix[list(positions)]
    _require_visible_index(version, owner)
    idx = load_index(version)
    info = idx.indexes.get(name) if name else next((item for item in idx.indexes.values() if item.embedder), None)
    if info is None or info.embedder is None:
        raise NoResultFound('이 색인에는 숫자로 변환한 조각이 없어요.')
    pairs = [(cid, row) for cid, row in zip(info.chunk_ids, info.rows) if row is not None]
    positions = np.linspace(0, len(pairs)-1, min(MAX_ROWS, len(pairs)), dtype=int) if pairs else []
    selected = [pairs[i] for i in positions]
    vectors = idx.vectors()[[row for _, row in selected]]
    return idx, info, selected, vectors


def same_model_vector(step, text, owner, identity, confirmed, key=None, passage=False, cached_only=False):
    path = cache_file('vectors', [identity, owner, step.model_dump(), text, passage])
    found = read_cached(path)
    if found is not None:
        return np.asarray(found, dtype=float)
    if cached_only or (step.op == 'openai' and not confirmed):
        return None
    model = get_embedder(step.op, step.params, openai_api_key=key)
    checkpoint()
    vector = model.embed_passages([text])[0] if passage else model.embed_query(text)
    write_cached(path, vector.tolist())
    return vector


def map_view(version, owner, name=None, query='', selected=0, confirmed=False, key=None,source_kind=None,record_id=None):
    idx, info, pairs, vectors = index_data(version, owner, name,source_kind,record_id)
    version=idx.index_version
    projection_path = cache_file('maps', [version,info.name,len(pairs),vectors.shape])
    projection = read_cached(projection_path)
    if projection is None:
        projection = pca(vectors)
        write_cached(projection_path, projection)
    points = []
    for i, ((cid,row), xy) in enumerate(zip(pairs, projection['points'])):
        unit = idx.by_id[cid]
        points.append({'id':cid,'row':row,'position':i,'x':xy[0],'y':xy[1], 'document':unit.source_file,
                       'section':unit.section_title, 'pages':unit.pdf_pages,'text':(unit.text or idx.index_text(info.name,cid) or '')[:1200]})
    selected = min(max(0,selected), max(0,len(pairs)-1))
    query_vector = same_model_vector(info.embedder,query,owner,version,confirmed,key) if query else None
    target = query_vector if query_vector is not None else vectors[selected] if len(vectors) else None
    nearest = neighbours(vectors,target,5, None if query_vector is not None else selected) if target is not None else []
    nearest = [{**points[row['position']], **row, 'chunk_id':points[row['position']]['id'],
                'label':f"{points[row['position']]['document']} · PDF {', '.join(map(str,points[row['position']]['pages']))}쪽",
                'source_file':points[row['position']]['document'], 'pdf_pages':points[row['position']]['pages']} for row in nearest]
    star = ((query_vector-np.asarray(projection['mean'])) @ np.asarray(projection['axes']).T).tolist() if query_vector is not None else None
    # Show a real disagreement, never invent a synonym success for hash embeddings.
    difference = None
    if query_vector is not None:
        from app.core.retrieval.tokenizer import tokenize
        bm = idx.bm25(info.name).search(tokenize(query),5)
        bm_ids = {row['chunk_id'] for row in bm}
        for row in nearest:
            point=points[row['position']]
            if point['id'] not in bm_ids:
                overlap=sorted(set(words(query)) & set(words(point['text'])))
                difference={'direction':'dense','point':point,'overlap':overlap,
                            'message': '겹치는 단어가 없어도 이 변환 모델에서는 가까운 조각이에요.' if not overlap else '겹치는 단어가 있지만 두 방법의 순위가 달라요.'}
                break
        if difference is None:
            dense_ids={points[row['position']]['id'] for row in nearest}
            other=next((row for row in bm if row['chunk_id'] not in dense_ids),None)
            if other:
                unit=idx.by_id[other['chunk_id']]
                difference={'direction':'bm25','point':{'text':unit.text[:1200],'pages':unit.pdf_pages,'document':unit.source_file},
                            'overlap':sorted(set(words(query)) & set(words(unit.text))), 'message':'단어로 찾기에서는 앞에 왔지만 뜻으로 찾기 다섯 조각에는 없어요.'}
    return {'points':points,'dimension':int(vectors.shape[1]),'total':len(info.chunk_ids),'sampled':len(pairs),
            'selected':selected,'head':vectors[selected,:12].tolist() if len(vectors) else [],'neighbours':nearest,'query_point':star,
            'requires_confirmation':bool(query and query_vector is None),'estimate':estimate(info.embedder.model_dump(),[query]),
            'model':info.embedder.model_dump(),'index':info.name,'difference':difference,
            'hash_notice':info.embedder.op=='hash'}


def word_view(version, owner, name=None, query='', confirmed=False, key=None,source_kind=None,record_id=None):
    idx, info, _, _ = index_data(version,owner,name,source_kind,record_id)
    version=idx.index_version
    terms=vocabulary([text[:4000] for text in info.texts[:2000]])
    step=info.embedder
    identity=[VOCABULARY_VERSION,version,info.name,step.model_dump(),digest(terms),owner]
    path=cache_file('words',identity)
    with _LOCKS[int(digest(identity)[:8],16)%len(_LOCKS)]:
        cached=read_cached(path)
        if cached is None:
            if step.op=='openai' and not confirmed:
                return {'terms':terms,'count':len(terms),'requires_confirmation':True,'estimate':estimate(step.model_dump(),terms),'neighbours':[]}
            model=get_embedder(step.op,step.params,openai_api_key=key)
            vectors=model.embed_passages(terms).tolist() if terms else []
            cached={'terms':terms,'vectors':vectors}
            write_cached(path,cached)
    terms=cached['terms']
    query=query.strip() or (terms[0] if terms else '')
    if query in terms:
        position=terms.index(query); target=cached['vectors'][position]
    elif query:
        position=None
        target=same_model_vector(step,query,owner,version,confirmed,key,passage=True)
        if target is None:
            return {'terms':terms,'count':len(terms),'query':query,'requires_confirmation':True,'estimate':estimate(step.model_dump(),[query]),'neighbours':[],'cached':True}
    else:
        target=None; position=None
    nearest=neighbours(cached['vectors'],target,8,position) if target is not None and terms else []
    return {'terms':terms,'count':len(terms),'query':query,'cached':True,'requires_confirmation':False,
            'neighbours':[{**row,'word':terms[row['position']]} for row in nearest]}
