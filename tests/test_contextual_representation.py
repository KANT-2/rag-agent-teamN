from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from app.operators import contextual_generation as generation
from app.operators import contextual_prefix as frozen


def chunk(cid,body,doc='manual.pdf'):
    return SimpleNamespace(chunk_id=cid,source_file=doc,text=body,passage=body,
                           section_path=['장'],pdf_pages=[1],applicable_models=[])


def test_frozen_prefix_is_source_bound_and_preserves_passage(monkeypatch):
    a=chunk('a','원문');b=chunk('b','고정 문서','fixed.pdf')
    raw={'documents':[a.source_file],'chunks':{'a':{'document':a.source_file,'source_sha256':sha256(a.text.encode()).hexdigest(),'prefix':'검색 설명'}}}
    monkeypatch.setattr(frozen.input_blobs,'get',lambda ref:json.dumps(raw))
    p=frozen.ContextPrefixParams(content_ref={'sha256':'0'*64,'chars':1})
    assert frozen.contextual_prefix([a,b],p)==['검색 설명\n장\n원문','장\n고정 문서']
    assert a.passage=='원문'
    with pytest.raises(ValueError):frozen.contextual_prefix([chunk('a','바뀐 원문'),b],p)
    with pytest.raises(ValueError):frozen.contextual_prefix([chunk('x','원문'),b],p)


def test_generation_groups_by_source_and_preserves_order(monkeypatch):
    units=[chunk('x','첫 문서'),chunk('y','다른 문서','other.pdf'),chunk('z','뒤 문단')]
    seen=[]
    def generate(messages,size,*_):
        source=json.loads(messages[1]['content']);seen.append(source)
        return ['설명 '+v['passage'] for v in source['targets'].values()]
    monkeypatch.setattr(generation,'generate_batch',generate)
    monkeypatch.setattr(generation,'get_settings',lambda:SimpleNamespace(openai_endpoint=lambda key:('test',key)))
    ctx=SimpleNamespace(openai_api_key='test',cached=lambda stage,key,fn:fn())
    assert generation.generate_chunk_context(units,generation.GenerateContextParams(workers=1),ctx)==[
        '설명 첫 문서\n장\n첫 문서','설명 다른 문서\n장\n다른 문서','설명 뒤 문단\n장\n뒤 문단']
    assert len(seen)==2 and '다른 문서' not in seen[0]['document_context']
    assert '첫 문서' in seen[0]['document_context'] and '뒤 문단' in seen[0]['document_context']


def test_incomplete_context_batch_uses_exact_schema(monkeypatch):
    formats=[]
    def request(url, *, json, headers, timeout):
        formats.append(json['response_format']['type'])
        answer='{"1":"첫 항목"}' if len(formats)==1 else '{"1":"첫 항목","2":"둘째 항목"}'
        return SimpleNamespace(status_code=200,json=lambda:{'choices':[{'finish_reason':'stop','message':{'content':answer}}]})
    monkeypatch.setattr(generation,'post_with_retry',request)
    assert generation.generate_batch([],2,'test','http://localhost','test')==['첫 항목','둘째 항목']
    assert formats==['json_object','json_schema']
