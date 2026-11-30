"""Create source-only, chunk-specific retrieval prefixes with a document overview and neighboring text."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json

from pydantic import BaseModel, Field

from app.config import get_settings
from app.core.http import post_with_retry
from app.operators import operator
from app.operators.represent_ops import TextParams, text


INSTRUCTION = (
    '당신은 한국어 기술 설명서의 검색 색인을 만든다. 문서 개요와 인접 본문을 읽고 대상 청크마다 '
    '그 청크가 어떤 제품·기능·절차의 어느 부분인지 1~2개의 짧은 한국어 문장으로 설명하라. '
    '대명사나 잘린 표·그림의 참조를 문서에서 확인할 수 있을 때만 풀어라. 문서에 없는 사실을 추가하지 마라. '
    '질문을 만들거나 답하지 마라. 각 번호를 키, 설명을 문자열 값으로 하는 JSON 객체만 반환하라.'
)


class GenerateContextParams(BaseModel):
    model: str = Field(default='gpt-6-luna', min_length=1)
    batch_size: int = Field(default=12, ge=1, le=32)
    workers: int = Field(default=4, ge=1, le=8)
    document_chars: int = Field(default=16000, ge=2000, le=200000)
    base: TextParams = Field(default_factory=TextParams)


def document_overview(chunks, limit):
    pages = defaultdict(list)
    for chunk in chunks:
        pages[tuple(chunk.pdf_pages)].append(chunk)
    full = '\n'.join(f"[PDF {','.join(map(str,pagespec))}] "+'\n'.join(c.text for c in group) for pagespec,group in pages.items())
    if len(full)<=limit:
        return full
    entries = list(dict.fromkeys(' > '.join(c.section_path) for c in chunks if c.section_path))
    if not entries:
        entries = [f"PDF {','.join(map(str,p))} {group[0].text[:100]}" for p,group in pages.items()]
    # Retain headings from the beginning, middle, and end of a long manual.
    count=min(len(entries),max(1,limit//100))
    positions=sorted({int(i*(len(entries)-1)/max(1,count-1)) for i in range(count)})
    return '\n'.join(entries[i][:98] for i in positions)[:limit]


def contextual_messages(chunks, start, count, overview):
    group=chunks[start:start+count]
    nearby=chunks[max(0,start-2):start]+chunks[start+len(group):start+len(group)+2]
    targets={str(i+1):dict(page=c.pdf_pages,section=c.section_path,passage=c.passage) for i,c in enumerate(group)}
    source=dict(document=group[0].source_file,document_context=overview,
                surrounding=[dict(page=c.pdf_pages,passage=c.passage[:900]) for c in nearby],targets=targets)
    return [{'role':'system','content':INSTRUCTION},{'role':'user','content':json.dumps(source,ensure_ascii=False)}]


def generate_batch(messages, size, model, url, key):
    labels=[str(i) for i in range(1,size+1)]
    schema={'type':'object','properties':{label:{'type':'string'} for label in labels},
            'required':labels,'additionalProperties':False}
    formats=[{'type':'json_object'},{'type':'json_schema','json_schema':{'name':'chunk_contexts','strict':True,'schema':schema}}]
    for response_format in formats:
        payload=dict(model=model,messages=messages,reasoning_effort='none',max_completion_tokens=144*size+128,
                     response_format=response_format)
        response=post_with_retry(url.rstrip('/')+'/chat/completions',json=payload,headers={'Authorization':'Bearer '+key},timeout=180)
        if response.status_code!=200:
            raise RuntimeError(f'문서 맥락 생성 요청 실패 (HTTP {response.status_code})')
        choice=response.json()['choices'][0]
        try:
            prefixes=json.loads(choice['message']['content'])
        except (TypeError,ValueError):
            continue
        if choice['finish_reason']!='stop' or not isinstance(prefixes,dict) or set(prefixes)!=set(labels):
            continue
        values=[prefixes[label] for label in labels]
        if all(isinstance(v,str) and v.strip() and len(v)<=1200 for v in values):
            return [' '.join(v.splitlines()).strip() for v in values]
    raise ValueError('생성된 설명과 원본 청크 번호를 일대일로 검증하지 못했습니다.')


@operator('represent','generate_chunk_context','문서에서 검색용 청크 맥락 생성',GenerateContextParams,
          '짧은 문서 전체 또는 긴 문서의 전체 구간에서 고른 개요와 주변 청크를 읽어 각 청크의 색인용 설명을 생성합니다.',
          cache='summary',provider_scoped=True)
def generate_chunk_context(units,p,ctx):
    url,key=get_settings().openai_endpoint(ctx.openai_api_key)
    if not key:raise ValueError('문서 맥락 생성에 사용할 OpenAI 키가 필요합니다.')
    groups=defaultdict(list)
    for unit in units:groups[unit.source_file].append(unit)
    jobs=[]
    for chunks in groups.values():
        overview=document_overview(chunks,p.document_chars)
        for start in range(0,len(chunks),p.batch_size):
            batch=chunks[start:start+p.batch_size];messages=contextual_messages(chunks,start,p.batch_size,overview)
            jobs.append((batch,messages))
    def execute(job):
        batch,messages=job
        digest=sha256(json.dumps(messages,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
        prefixes=ctx.cached('summary',('chunk-context-v1',p.model,digest,len(batch)),
                            lambda:generate_batch(messages,len(batch),p.model,url,key))
        return dict(zip((c.chunk_id for c in batch),prefixes,strict=True))
    contexts={}
    with ThreadPoolExecutor(max_workers=p.workers) as pool:
        for batch in pool.map(execute,jobs):contexts.update(batch)
    return [contexts[c.chunk_id]+'\n'+body for c,body in zip(units,text(units,p.base,ctx),strict=True)]
