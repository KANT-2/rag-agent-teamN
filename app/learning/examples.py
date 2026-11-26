"""Small, local comparisons built with the same operators as the real pipeline."""
from __future__ import annotations

import difflib
import math
import re
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import NoResultFound

from app import operators
from app.cancellation import checkpoint
from app.config import ChunkingSpec, PipelineConfig, Step, baseline_config
from app.core.embedding.embedders import cosine_similarity_matrix
from app.core.retrieval.bm25 import BM25Index
from app.experiments import embedding_catalog, lab_history, setup
from app.experiments.data_versions import VersionRef
from app.experiments.workbench import records, steps
from app.learning.common import MAX_TEXT, cache_file, digest, estimate, read_cached, sample_question, words, write_cached
from app.learning.embedding import index_data, same_model_vector
from app.pipeline import previews, stages
from app.pipeline.offline import chunk_document, list_pdfs, require_pdf
from app.schemas.models import ContextRecord, Document, DocumentPage, SearchResult
from app.storage import db
from app.storage.models import WorkOutput

LOCAL = {'parse','chunking','bm25','fusion','context','prompt','query','validation'}


class ExampleRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    stage: str = Field(max_length=32)
    current: dict = {}
    changed: dict = {}
    work_id: str | None = Field(None,max_length=120)
    filename: str | None = Field(None,max_length=240)
    source: VersionRef | None = None
    source_stage: str | None = Field(None,max_length=24)
    index_version: str | None = Field(None,max_length=120)
    question: str = Field('',max_length=2000)
    dataset: str | None = Field(None,max_length=120)
    a_selection: setup.Selection | None = None
    b_selection: setup.Selection | None = None
    experiment_id: str | None = Field(None,max_length=120)
    execute: bool = False
    confirm_cost: bool = False

    @model_validator(mode='after')
    def limits(self):
        if self.stage not in stages.BY_KEY and self.stage != 'retrieval':
            raise ValueError('예시를 보여 줄 단계를 고르세요.')
        if len(str(self.current))+len(str(self.changed)) > 48000:
            raise ValueError('설정은 48,000자 안으로 적어 주세요.')
        return self


def is_contents_page(text: str) -> bool:
    lines=[line.strip() for line in text.splitlines() if line.strip()]
    leaders=sum(bool(re.search(r'(?:[.．·…⋯]\s*){3,}',line)) for line in lines)
    return bool(re.search(r'(목\s*차|table\s+of\s+contents|^contents\b)',text[:160],re.I) or
                (leaders>=3 and leaders>=len(lines)*.15))


def is_legal_page(text: str) -> bool:
    return bool(re.search(r'(상표|등록상표|저작권|법적 고지|면책|trademarks?|copyright|all rights reserved)',text[:2500],re.I))


@lru_cache(maxsize=32)
def _body_pages(filename, modified, size):
    import pymupdf
    with pymupdf.open(filename) as pdf:
        toc=pdf.get_toc()
        positions=set(range(min(64,len(pdf))))
        for _,title,page in toc[:48]:
            if not is_contents_page(title):positions.update(i for i in (page-1,page) if 0<=i<len(pdf))
        candidates=[]
        for i in sorted(positions):
            checkpoint()
            text=pdf[i].get_text()
            titles=[title for _,title,page in toc if page<=i+1]
            if i==0 or len(text.strip())<60 or is_contents_page(text) or is_legal_page(text) or (titles and is_contents_page(titles[-1])):
                continue
            candidates.append((len(text),i+1))
        return tuple(page for _,page in sorted(candidates,reverse=True))


def representative_page(path: Path, excluded=()) -> int:
    stat=path.stat()
    pages=_body_pages(str(path),stat.st_mtime_ns,stat.st_size)
    page=next((page for page in pages if page not in excluded),None)
    if page is None:raise ValueError('예시에 쓸 본문 쪽을 찾지 못했어요. 저장된 결과에서 원문을 확인해 주세요.')
    return page


def source(req, owner):
    work=records.get_record(req.work_id,owner,shared=True) if req.work_id else None
    if work:
        paths=[require_pdf(name) for name in work['state']['source_files']]
    elif req.filename:
        paths=[require_pdf(req.filename)]
    elif req.source:
        stage=req.source_stage or 'pdf'
        if stage=='pdf':
            from app.experiments.data_versions import _parsed
            document,_,_=_parsed(req.source,owner)
            paths=[require_pdf(document.source_file)]
        elif stage in {'chunking','embedding'}:
            module=__import__('app.experiments.'+('chunk_catalog' if stage=='chunking' else 'embedding_catalog'),fromlist=['catalog_records'])
            record=next((item for item in module.catalog_records(owner) if item['kind']==req.source.kind and item['record_id']==req.source.record_id),None)
            if record is None:
                raise NoResultFound('선택한 데이터 결과를 찾을 수 없어요.')
            names=record.get('documents') or [record.get('filename')]
            paths=[require_pdf(name) for name in names if name]
        else:
            raise ValueError('이 예시에서 사용할 수 없는 입력이에요.')
    else:
        paths=list_pdfs()
    if not paths:
        raise NoResultFound('예시에 쓸 문서가 없어요. 문서를 먼저 준비해 주세요.')
    from app.pipeline.document_catalog import document_info
    base=baseline_config()
    path=page=None
    for candidate in sorted(paths,key=lambda value:(document_info(value)['page_count'] or math.inf,value.stat().st_size)):
        try: number=representative_page(candidate)
        except ValueError: continue
        # A short quick guide may have no sections at all. With section exclusion
        # enabled it cannot demonstrate chunk boundaries; try another real manual.
        if req.stage=='chunking':
            found=False
            stat=candidate.stat()
            for number in _body_pages(str(candidate),stat.st_mtime_ns,stat.st_size)[:12]:
                doc,body=parse_page(candidate,number,base.parse.model_dump())
                config=req.current or base.chunking.model_dump()
                if chunk_sample(doc,body,base,config)['count']:
                    found=True;break
            if not found:continue
        path,page=candidate,number;break
    if path is None:
        raise ValueError('이 문서와 설정에서 예시에 쓸 본문을 찾지 못했어요. 목차 제외 설정을 확인하거나 다른 입력 문서를 골라 주세요.')
    base=baseline_config()
    question=req.question or (work or {}).get('question') or sample_question([p.name for p in paths])
    return work,path,page,base,question


def parse_page(path,page,config):
    step=Step.model_validate(config)
    if step.op not in {'pymupdf','pdfplumber','pymupdf4llm'}:
        raise ValueError('자동 예시는 로컬 PDF 읽기 방식 세 가지로 볼 수 있어요.')
    params={**step.params,'extract_images':False,'extract_links':False}
    parsed=previews.document_page(path,page,Step(op=step.op,params=params),include_image=False,include_metadata=True)
    doc, content=parsed['document'],parsed['page']
    content=content.model_copy(update={'text':content.text[:MAX_TEXT],'raw_text':content.raw_text[:MAX_TEXT]})
    return doc,content


def chunk_sample(document,page,base,config):
    config=stages.normalize('chunking',config)
    cfg=base.model_copy(update={'chunking':ChunkingSpec.model_validate(config)})
    _,chunks=chunk_document(document,[page],cfg)
    leaf=config['levels'][-1]['name']
    rows=[chunk.model_dump(mode='json') for chunk in chunks if chunk.level==leaf][:100]
    previous=0
    for row in rows:
        overlap=max(0,min(previous,row['char_end'])-row['char_start'])
        row['overlap_text']=row['text'][:overlap]
        previous=row['char_end']
    return {'rows':rows,'count':len(chunks),'chars':sum(len(row['text']) for row in rows),'text':page.text}


def rank_rows(rows,question,top_k,params=None):
    from app.operators.retrieval_tokenizers import tokenize,tokenize_many
    params=params or {}
    mode=params.get('tokenizer','kiwi')
    ids=[row['chunk_id'] for row in rows]
    bm=BM25Index(ids,tokenize_many([row['text'] for row in rows],mode),k1=params.get('k1',1.5),b=params.get('b',.75),idf_variant=params.get('idf','lucene'))
    ranked=bm.search(tokenize(question,mode),max(30,min(500,len(rows))))
    by_id={row['chunk_id']:row for row in rows}
    return [{**by_id[row['chunk_id']],**row,'rank':i+1,'included':i<top_k} for i,row in enumerate(ranked)]


def select_context(rows,config):
    from app.core.generation.context import assemble_context
    params=operators.get('context',config.get('op','budget')).parse(config.get('params',{}))
    hits=[SearchResult.model_validate({**row,'pdf_page':(row.get('pdf_pages') or [1])[0],
          'score':row.get('score',1.0),'rank':i+1,'retrieval_method':'example'}) for i,row in enumerate(rows)]
    contexts,excluded=assemble_context(hits,{},top_k=params.top_k,max_tokens=params.max_tokens,order=params.order,dedupe=params.dedupe)
    included={row.chunk_id for row in contexts}
    reasons={row.chunk_id:row.reason for row in excluded}
    return {'rows':[{**row,'included':row['chunk_id'] in included,'reason':reasons.get(row['chunk_id'])} for row in rows],
            'count':len(contexts),'chars':sum(len(row.text) for row in contexts),'contexts':contexts}


def prompt_sample(question,rows,config):
    contexts=select_context(rows,{'op':'budget','params':{'top_k':5,'max_tokens':3000}})['contexts']
    op=operators.get('prompt',config.get('op','manual_qa'))
    messages,_=op.fn(question,contexts,op.parse(config.get('params',{})),SimpleNamespace(mode='rag',query=SimpleNamespace(detected_models=[])))
    return {'text':'\n\n'.join(f"{message['role']}: {message['content']}" for message in messages),'messages':messages,'rows':[]}


def local_compare(stage,current,changed,document,page,base,question,ranking=None,candidates=None):
    """Pure calculation surface used by the API and table-driven unit tests."""
    def one(config):
        if stage=='chunking':
            return chunk_sample(document,page,base,config)
        if stage in {'bm25','dense','retrieval'}:
            top=int(config.get('top_k') or (config.get('step') or config).get('params',{}).get('top_k') or 30)
            rows=ranking if ranking is not None else rank_rows((candidates if candidates is not None else chunk_sample(document,page,base,base.chunking.model_dump())['rows']),question,top,(config.get('step') or config).get('params',{}))
            return {'rows':[{**row,'included':i<top,'rank':i+1} for i,row in enumerate(rows)],'count':min(top,len(rows)),'cutoff':top}
        if stage=='context':
            rows=ranking if ranking is not None else rank_rows(chunk_sample(document,page,base,base.chunking.model_dump())['rows'],question,30)
            result=select_context(rows,config); result.pop('contexts'); return result
        if stage=='prompt':
            rows=ranking if ranking is not None else rank_rows(chunk_sample(document,page,base,base.chunking.model_dump())['rows'],question,30)
            return prompt_sample(question,rows,config)
        return {'text':page.text,'rows':[]}
    return one(current),one(changed)


def saved(work,stage,config,question):
    if not work:
        return None
    # A setting is reusable only for the same work, config and question.
    rows=db.rows(select(WorkOutput).where(WorkOutput.work_id==work['work_id'],WorkOutput.stage==stage)
                 .order_by(WorkOutput.completed_at.desc()).limit(20))
    for row in rows:
        if row['config'] != config:
            continue
        if stage not in {'parse','chunking','embed'}:
            question_id=row['inputs'].get('query')
            prior=records.read_output(question_id,payload=True) if question_id else None
            if not prior or prior['payload'].get('query',{}).get('raw_question') != question:
                continue
        return {'text':row['summary'].get('answer') or row['summary'].get('input_text',''),
                'rows':row['payload'].get('rows',[])[:30],'summary':row['summary'],'stored':True}
    return None


def compare(req: ExampleRequest,owner,key=None):
    work,path,page_number,base,question=source(req,owner)
    current=req.current or (work['state']['configs'].get(req.stage) if work else None) or next((item['config'] for item in stages.templates(base) if item['key']==req.stage),{})
    changed=req.changed or current
    if req.a_selection is not None:
        current=setup.selection_config(req.stage,req.a_selection,owner)[0]
    if req.b_selection is not None:
        changed=setup.selection_config(req.stage,req.b_selection,owner)[0]
    if req.experiment_id:
        from app.experiments.plans import _baseline_stage
        from app.storage.models import Experiment
        from app.storage import access
        exp=db.row(select(Experiment).where(Experiment.experiment_id==req.experiment_id))
        if exp is None:
            raise NoResultFound('기준 실험을 찾을 수 없어요.')
        import yaml
        config=PipelineConfig.model_validate(yaml.safe_load(exp['config_yaml'])) if exp.get('config_yaml') else base
        current=next((item['config'] for item in stages.templates(config) if item['key']==req.stage),current)
    document=page=None
    if work and work['state']['outputs'].get('parse'):
        parsed=records.read_output(work['state']['outputs']['parse'],payload=True)
        rows=[row for row in parsed['payload'].get('rows',[]) if row.get('source_file')==path.name and row.get('text')]
        selected=next((row for row in rows if row['pdf_page']==page_number),next((row for row in rows if row['pdf_page']>1),rows[0] if rows else None))
        doc=next((row for row in parsed['payload'].get('documents',[]) if row.get('source_file')==path.name),None)
        if selected and doc:
            document=Document.model_validate(doc);page=DocumentPage.model_validate(selected);page_number=page.pdf_page
    if page is None and req.source and (req.source_stage or 'pdf')=='pdf':
        from app.experiments.data_versions import _parsed
        document,pages,_=_parsed(req.source,owner)
        candidates=[item for item in pages if item.pdf_page>1 and item.text.strip() and not is_contents_page(item.text) and not is_legal_page(item.text)]
        page=next((item for item in candidates if item.pdf_page==page_number),next(iter(candidates),None))
        if page:page_number=page.pdf_page
    if page is None:
        document,page=parse_page(path,page_number,base.parse.model_dump())
    page=page.model_copy(update={'text':page.text[:MAX_TEXT],'raw_text':page.raw_text[:MAX_TEXT]})
    left=right=None; requires=False; quotes=[]
    if req.stage=='parse':
        sides=[]
        for config in (current,changed):
            _,parsed=parse_page(path,page_number,config)
            tables=[table.markdown for table in parsed.tables]
            sides.append({'text':parsed.text+('\n\n'+'\n'.join(tables) if tables else ''),'tables':tables,'rows':[],
                          'removed_lines':[line for line in parsed.raw_text.splitlines() if line.strip() and line not in parsed.text]})
        left,right=sides
    elif req.stage in {'embed','generation','rerank','query_embedding'}:
        sides=[]
        for config in (current,changed):
            found=saved(work,req.stage,config,question)
            cache=cache_file('examples',[owner,req.work_id,path.name,path.stat().st_mtime_ns,page_number,req.stage,config,question])
            found=found or read_cached(cache)
            texts=[page.text[:3000]]
            quote=estimate(config if req.stage in {'embed','generation'} else base.indexes[-1].embedder.model_dump(),texts,256 if req.stage=='generation' else 0)
            quotes.append(quote)
            if found is None and req.execute:
                if not req.confirm_cost:
                    raise ValueError('예상 비용과 시간을 확인한 뒤 예시 실행을 눌러 주세요.')
                if req.stage=='embed':
                    from app.operators.embed_ops import get_embedder
                    vector=get_embedder(config['op'],config.get('params',{}),openai_api_key=key).embed_passages(texts)[0]
                    found={'text':texts[0],'head':vector[:12].tolist(),'dimension':len(vector),'rows':[]}
                elif req.stage=='generation':
                    sample=chunk_sample(document,page,base,base.chunking.model_dump())['rows']
                    messages=prompt_sample(question,sample,base.prompt.model_dump())['messages']
                    op=operators.get('generate',config['op'])
                    params=op.parse({**config.get('params',{}),'max_output_tokens':min(256,config.get('params',{}).get('max_output_tokens') or 256)})
                    output=op.fn(messages,params,SimpleNamespace(openai_api_key=key))
                    found={'text':output['text'],'rows':[]}
                elif work:
                    preview=steps.preview_stage(work['work_id'],owner,req.stage,steps.StagePreviewRequest(config=config,revision=work['revision'],question=question),key)
                    found={'text':preview.get('summary',{}).get('input_text',''),'rows':preview.get('rows',[]),'summary':preview.get('summary')}
                else:
                    raise ValueError('이 예시는 색인을 만든 단계별 작업에서 실행해 주세요.')
                write_cached(cache,found)
            if found is None:
                requires=True; found={'text':'저장된 결과가 없어요. 비용과 시간을 확인하고 예시를 실행해 보세요.','rows':[]}
            sides.append(found)
        left,right=sides
    else:
        ranking=None
        candidates=None
        if work and work['state']['outputs'].get('chunking'):
            chunked=records.read_output(work['state']['outputs']['chunking'],payload=True)
            candidates=chunked['payload'].get('rows',[])[:2000]
        elif req.source and req.source_stage=='chunking':
            from app.experiments.data_versions import _chunks
            candidates=[row.model_dump() for row in _chunks(req.source,owner)[:2000]]
        version=req.index_version
        if work and work['state']['outputs'].get('embed'):
            version=records.read_output(work['state']['outputs']['embed'])['summary']['index_version']
        if version or (req.source and req.source_stage=='embedding'):
            idx,info,pairs,vectors=index_data(version,owner,source_kind=req.source.kind if req.source else None,record_id=req.source.record_id if req.source else None)
            version=idx.index_version
            if req.stage in {'dense','fusion'}:
                vector=same_model_vector(info.embedder,question,owner,version,req.execute and req.confirm_cost,key,cached_only=not req.execute)
                if vector is None and work and work['state']['outputs'].get('query_embedding') and question==work['question']:
                    vector=np.asarray(records.read_output(work['state']['outputs']['query_embedding'],payload=True)['payload']['rows'])
                if vector is not None:
                    order=np.argsort(-(cosine_similarity_matrix(vectors,np.asarray(vector)[None,:])[:,0]))[:60]
                    ranking=[{**idx.by_id[pairs[i][0]].model_dump(),'score':float(cosine_similarity_matrix(vectors[i:i+1],np.asarray(vector)[None,:])[0,0])} for i in order]
                else:
                    requires=True; quotes=[estimate(info.embedder.model_dump(),[question])]
            else:
                ranking=rank_rows([idx.by_id[cid].model_dump() for cid in info.chunk_ids[:2000]],question,60)
            if req.stage=='fusion' and ranking is not None:
                from app.pipeline.online import QueryContext, to_result
                from app.observability.tracer import Tracer
                from app.pipeline.presets import bind_to_index
                query=QueryContext(base,idx,Tracer(record=False),question,key)
                dense=[to_result(idx.by_id[row['chunk_id']],row['score'],i+1,'dense') for i,row in enumerate(ranking)]
                bm=rank_rows([idx.by_id[cid].model_dump() for cid in info.chunk_ids[:2000]],question,60)
                lexical=[to_result(idx.by_id[row['chunk_id']],row['score'],i+1,'bm25') for i,row in enumerate(bm)]
                sides=[]
                for config in (current,changed):
                    step=config.get('step') or {'op':'rrf'}
                    query.top_k=int(config.get('top_k',10)); query.weights=config.get('weights') or {'dense':config.get('dense_weight',1),'bm25':config.get('bm25_weight',1)}
                    op=operators.get('fuse',step['op'])
                    merged=op.fn({'dense':dense,'bm25':lexical},op.parse(step.get('params',{})),query)
                    sides.append({'rows':[row.model_dump() for row in merged],'count':len(merged),
                                  'rankings':{'dense':[{'id':row.chunk_id,'label':f'PDF {row.pdf_page}쪽'} for row in dense],'bm25':[{'id':row.chunk_id,'label':f'PDF {row.pdf_page}쪽'} for row in lexical]}})
                left,right=sides
        if left is None:
            if req.stage in {'dense','fusion'} and ranking is None:
                requires=True
                left=right={'rows':[],'text':'먼저 검색 색인을 만들고 예시 질문을 변환해 주세요. 뜻 점수를 지어내지 않아요.'}
            else:
                left,right=local_compare(req.stage,current,changed,document,page,base,question,ranking,candidates)
    if req.stage=='chunking' and not left['count'] and not right['count']:
        tried={page_number}
        for _ in range(12):
            try:next_page=representative_page(path,tried)
            except ValueError:break
            tried.add(next_page)
            document,page=parse_page(path,next_page,base.parse.model_dump());page_number=next_page
            left,right=local_compare(req.stage,current,changed,document,page,base,question)
            if left['count'] or right['count']:break
    if req.stage=='chunking':
        total_pages=sum(previews.document_metadata(require_pdf(name))['page_count'] for name in work['state']['source_files']) if work else previews.document_metadata(path)['page_count']
        for side in (left,right):
            side['estimated_total']=side['count']*total_pages
        if not left['count'] and not right['count']:
            summary='이 본문 쪽은 두 설정의 제외 규칙에 걸려 조각이 생기지 않았어요. 표지·목차 제외와 절 구분 설정을 확인해 주세요.'
        elif current==changed:
            summary=f"지금 설정으로 이 쪽을 조각 {left['count']}개로 나눴어요. 전체 약 {left['estimated_total']:,}개로 추정해요. 쪽마다 글의 양은 달라요."
        else:summary=f"이 쪽의 조각 {left['count']}개 → {right['count']}개예요. 전체 약 {left['estimated_total']:,}개 → {right['estimated_total']:,}개로 추정해요. 쪽마다 글의 양은 달라요."
    elif 'count' in left and 'count' in right:
        summary=f"같은 예시에서 남기는 조각 {left['count']}개 → {right['count']}개예요."
    else:
        summary='같은 문서와 질문에서 달라지는 부분을 표시했어요.'
    for side in (left,right):
        side['rows']=side.get('rows',[])[:60]
    diff=list(difflib.ndiff(left.get('text','').splitlines(),right.get('text','').splitlines()))[:300]
    return {'current':left,'changed':right,'summary':summary,'diff':diff,'question':question,
            'source':{'filename':path.name,'page':page_number,'text':page.raw_text},'requires_execution':requires,'estimates':quotes}
