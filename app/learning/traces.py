"""Answer-first trace views and source-aware gold-page survival diagnostics."""
from __future__ import annotations

import re
from functools import lru_cache

from sqlalchemy import select, func
from sqlalchemy.exc import NoResultFound

from app.cancellation import checkpoint
from app.config import get_settings
from app.evaluation.dataset import list_datasets, load_dataset
from app.learning.common import words
from app.observability.tracer import load_trace_for_owner
from app.schemas.models import EvaluationCase
from app.storage import db, run_records
from app.storage.artifacts import read_json
from app.storage.models import Experiment, Run, WorkTrace

KINDS={'dense_retrieval':'dense','bm25_retrieval':'bm25','rrf_fusion':'fusion','weighted_fusion':'fusion','reranking':'rerank',
       'context_assembly':'context','llm_generation':'generation','citation_validation':'validation','query_processing':'query',
       'prompt_construction':'prompt','query_embedding':'query_embedding','mmr':'mmr','expand_parent':'expand_parent','expand_neighbors':'expand_neighbors','expand_section':'expand_section'}


def kind(name):
    return KINDS.get((name or '').split('/')[-1].split(':')[0].split('#')[0].split('.')[-1],(name or '').split('/')[-1].split(':')[0].split('#')[0].split('.')[-1])


def hydrate(reference):
    if not isinstance(reference,dict):
        return reference or {}
    if reference.get('artifact'):
        try:
            return read_json(reference['artifact'])
        except (FileNotFoundError, ValueError):
            return reference.get('summary',{})
    return reference.get('inline',reference.get('summary',reference))


def rows_of(output):
    if isinstance(output,list):
        return output
    if not isinstance(output,dict):
        return []
    for field in ('results','included','rows','rerank','fused','citations'):
        if isinstance(output.get(field),list):
            return output[field]
    return []


def gold_for(question, cases):
    normalized=' '.join(question.split())
    matches=[case for case in cases if ' '.join(case.get('question','').split())==normalized]
    candidates=[]
    for case in matches:
        locations={(case.get('gold_source_file'),int(page)) for page in case.get('gold_pdf_pages',[]) if case.get('gold_source_file')}
        for source in case.get('gold_sources',[]):
            filename=source.get('source_file') or source.get('gold_source_file')
            locations.update((filename,int(page)) for page in source.get('pdf_pages',source.get('gold_pdf_pages',[])) if filename)
        if locations:
            candidates.append(locations)
    if not candidates:
        return [],False
    if any(candidate != candidates[0] for candidate in candidates[1:]):
        return [],True
    return [{'source_file':filename,'pdf_page':page} for filename,page in sorted(candidates[0])],False


def matches_gold(row,gold,citation=False):
    if not isinstance(row,dict):
        return False
    row={**row.get('chunk',{}),**row}
    if citation and (row.get('exists_in_context') is False or row.get('page_matches') is False):
        return False
    pages=[row['pdf_page']] if citation and row.get('pdf_page') else row.get('pdf_pages',[])
    if citation and not row.get('pdf_page') and len(pages)!=1:
        return False  # a merged range does not identify the actual cited page
    return any(row.get('source_file')==item['source_file'] and item['pdf_page'] in pages for item in gold)


def diagnose(stations,gold):
    if not gold:
        return {'stations':[],'message':'정답 쪽을 아직 몰라요. 위의 근거와 상위 조각을 확인해 보세요.','first_failure':None,'option':None}
    trail=[]
    for station in stations:
        key=station['kind']
        if key not in {'dense','bm25','fusion','rerank','context','validation','mmr','expand_parent','expand_section','expand_neighbors'}:
            continue
        hits=[row for row in station.get('rows',[]) if matches_gold(row,gold,key=='validation')]
        rank=min((row.get('rank',i+1) for i,row in enumerate(station.get('rows',[])) if row in hits),default=None)
        trail.append({'kind':key,'stage_id':station.get('stage_id'),'rank':rank,'survived':bool(hits),'recorded':station.get('recorded',True)})
    parallel=[row for row in trail if row['kind'] in {'dense','bm25'} and row['recorded']]
    prior=any(row['survived'] for row in parallel)
    failed=None
    for item in trail:
        if not item['recorded'] or item['kind'] in {'dense','bm25'}:
            continue
        if prior and not item['survived']:
            failed=item; break
        prior=item['survived']
    page_text=', '.join(f"{row['source_file']} p.{row['pdf_page']}" for row in gold)
    if failed:
        names={'fusion':'결과 합치기','rerank':'다시 순위 매기기','context':'근거 모으기','validation':'답의 인용','mmr':'비슷한 조각 줄이기','expand_parent':'큰 조각까지 함께 보기','expand_section':'같은 절까지 함께 보기','expand_neighbors':'앞뒤 조각 함께 보기'}
        option='context' if failed['kind']=='context' else 'generation' if failed['kind']=='validation' else 'fusion' if failed['kind']=='fusion' else 'rerank'
        earlier=next((row for row in reversed(trail[:trail.index(failed)]) if row['rank']),None)
        message=f"정답 쪽 {page_text}가 {('앞 단계 '+str(earlier['rank'])+'위에서 남아 있었지만, ') if earlier else ''}{names.get(failed['kind'],failed['kind'])}에서 빠졌어요."
    elif parallel and not any(row['survived'] for row in parallel):
        failed=parallel[0]; option='dense'; message=f'정답 쪽 {page_text}를 기록된 검색 후보에서 찾지 못했어요. 후보 수와 질문 표현을 바꿔 보세요.'
    else:
        option=None; message=f'정답 쪽 {page_text}의 이동을 아래 역에서 확인해 보세요. 한 검색 방법이 놓쳐도 다른 방법이 찾아올 수 있어요.'
    return {'stations':trail,'message':message,'first_failure':failed['kind'] if failed else None,'option':option}



def station_summary(stage, rows):
    output=stage.get('output') or {}
    if not isinstance(output,dict):
        return None
    summary={**(stage.get('output_reference') or {}).get('summary',{}),**output.get('summary',{}),**output}
    name=kind(stage.get('stage_name'))
    if name=='query':
        if isinstance(output.get('query_tokens'),list): return f"검색어 {len(output['query_tokens'])}개"
        if output.get('normalized'): return f"정리한 질문 {len(output['normalized'])}자"
    if name in {'query_embedding','embedding'}:
        dim=summary.get('dim') or summary.get('dimension')
        if dim: return f"숫자 {dim:,}개" if name=='query_embedding' else f"숫자 {dim:,}개씩 변환"
    if name=='context':
        return f"근거 {len(rows)}개 · {sum(len(row.get('text','')) for row in rows if isinstance(row,dict)):,}자"
    if name=='prompt' and isinstance(output.get('messages'),list):
        return f"지시문 {len(output['messages'])}개 · {sum(len(row.get('content','')) for row in output['messages']):,}자"
    if name=='generation':
        answer=output.get('answer') or output.get('text')
        if answer: return f"답 {len(answer):,}자"
    if name=='validation' and 'citations' in output:
        return f"인용 {len(output['citations'])}개 확인"
    if rows or any(key in output for key in ('results','fused','rerank')):
        return f"후보 {len(rows)}개"
    if name in {'pdf_parsing','parse'}:
        count=summary.get('pages') or (output.get('document') or {}).get('page_count')
        if count is not None: return f"문서 {count:,}쪽"
    return None


def summarize(stages, result=None, question='', cases=None, config=None):
    result=result or {}; config=config or result.get('pipeline_config') or {}
    stations=[]
    for stage in stages:
        output=stage.get('output',{})
        input=stage.get('input',{})
        rows=rows_of(output)
        stations.append({**stage,'kind':kind(stage.get('stage_name')),'rows':rows,'recorded':bool(output),
                         'seconds':round(float(stage.get('duration_ms') or 0)/1000,3),
                         'summary_text':station_summary(stage,rows)})
        if not question and isinstance(input,dict):
            question=input.get('question') or input.get('raw_question') or question
    answer=result.get('generation',{}).get('answer') or result.get('final_answer') or next((stage['output'].get('answer') for stage in reversed(stages) if kind(stage.get('stage_name'))=='generation' and isinstance(stage.get('output'),dict)), '')
    validation=result.get('validation') or next((stage['output'] for stage in reversed(stages) if kind(stage.get('stage_name'))=='validation' and isinstance(stage.get('output'),dict)),{})
    contexts=result.get('context') or next((station['rows'] for station in reversed(stations) if station['kind']=='context'),[])
    by_id={row['chunk_id']:row for row in contexts if isinstance(row,dict) and row.get('chunk_id')}
    citations=[{**by_id.get(row.get('chunk_id'),{}),**row} for row in validation.get('citations',[]) if isinstance(row,dict)]
    for station in stations:
        if station['kind']=='validation': station['rows']=citations
    gold,ambiguous=gold_for(question,cases or [])
    used=any(matches_gold(row,gold,True) for row in citations) if gold else None
    uncertain=bool(gold and not used and any(row.get('source_file')==g['source_file'] and g['pdf_page'] in row.get('pdf_pages',[]) and not row.get('pdf_page') and len(row.get('pdf_pages',[]))>1 for row in citations for g in gold))
    if uncertain or not answer or not validation.get('status'): used=None
    parents={stage.get('parent_stage_id') for stage in stages if stage.get('parent_stage_id')}
    elapsed=result.get('total_ms') or max((stage.get('duration_ms') or 0 for stage in stages if not stage.get('parent_stage_id')),default=0)
    seconds=float(elapsed)/1000
    leaves=[station for station in stations if station.get('stage_id') not in parents and station['kind'] not in {'rag_pipeline','workbench_step','build_index'}]
    slowest=max(leaves,key=lambda row:row['seconds'],default=None)
    time_story=f"가장 오래 걸린 {slowest['kind']} 단계가 전체 {seconds:.2f}초 중 {slowest['seconds']:.2f}초({min(100,round(slowest['seconds']/seconds*100))}%)를 썼어요." if slowest and seconds else '걸린 시간을 아직 기록하지 못했어요.'
    status=validation.get('status')
    check={'valid':'답에 적힌 쪽수가 근거와 맞아요.','no_citation':'답에 근거 쪽수가 없어요.','page_mismatch':'답의 쪽수와 근거 쪽수가 달라요.','insufficient_evidence':'답을 뒷받침할 근거가 부족해요.'}.get(status,'근거 확인 결과를 살펴봐 주세요.' if status else '근거 확인 기록이 없어요.')
    verdict='답을 쓰지 않은 실행이라 정답 쪽 사용 판정은 보류했어요.' if not answer else '근거 확인 기록이 없어 판정을 보류했어요.' if not validation.get('status') else '평가셋마다 정답 쪽이 달라 판정을 보류했어요.' if ambiguous else '인용 범위만 기록돼 정답 한 쪽을 썼는지 알 수 없어요.' if uncertain else ('정답 쪽을 근거로 썼어요.' if used else '정답 쪽을 근거로 쓰지 못했어요.') if gold else '정답 쪽을 아직 몰라요.'
    summary_config=human_config(config)
    return {'question':question,'answer':answer or '저장된 답이 없어요.','citations':citations,'context':contexts,'validation':status,
            'validation_text':check,'gold':gold,'gold_used':used,'verdict':verdict,'seconds':seconds,'diagnosis':diagnose(stations,gold),
            'stations':stations,'config':config,'settings':summary_config,'time_story':time_story,'slowest':slowest['kind'] if slowest else None,
            'error':next((stage.get('error_message') for stage in reversed(stages) if stage.get('error_message')),None)}


def human_config(config):
    if not config:
        return ['이전 기록에 전체 설정이 남아 있지 않아요.']
    last=(config.get('chunking',{}).get('levels') or [{}])[-1]
    size=next((step.get('params',{}).get('size') for step in reversed(last.get('steps',[])) if step.get('params',{}).get('size')),None)
    retrieval=(config.get('retrieval') or [{}])[-1]
    methods={row.get('op') for row in retrieval.get('retrievers',[])}
    return [f'조각 {size}자' if size else '조각 기본 크기', '뜻+단어로 찾기' if methods=={'dense','bm25'} else '뜻으로 찾기' if 'dense' in methods else '단어로 찾기',
            '다시 순위 매기기 켬' if config.get('post') else '다시 순위 매기기 끔',f"근거 {config.get('context',{}).get('params',{}).get('top_k',5)}개",
            f"답 모델 {config.get('generation',{}).get('params',{}).get('model') or config.get('generation',{}).get('op','기록 없음')}"]


def load_cases():
    out=[]
    for name in list_datasets():
        checkpoint()
        try:
            cases,_=load_dataset(name)
            out.extend(case.model_dump() for case in cases)
        except (ValueError,OSError):
            continue
    return out


def view(trace_id,owner):
    stages=load_trace_for_owner(trace_id,owner)
    if not stages: raise NoResultFound('실행 기록을 찾을 수 없어요.')
    record=db.row(select(Run).where(Run.trace_id==trace_id))
    result=run_records.get_run(record['run_id'],owner)['result'] or {} if record else {}
    config=result.get('pipeline_config') or result.get('config') or {}
    if not config:
        root=next((stage.get('config_snapshot') for stage in stages if isinstance(stage.get('config_snapshot'),dict) and stage['config_snapshot'].get('chunking')),None)
        config=root or {}
    if not config:
        work_link=db.row(select(WorkTrace.work_id).where(WorkTrace.trace_id==trace_id))
        if work_link:
            from app.experiments.workbench.records import get_record
            work=get_record(work_link['work_id'],owner,shared=True)
            config=work['state']['base']
            from app.storage.models import WorkOutput
            from app.experiments.workbench.records import read_output
            from app.pipeline import stages as stage_specs
            answer=db.row(select(WorkOutput).where(WorkOutput.trace_id==trace_id,WorkOutput.stage=='generation'))
            if answer:
                configs={key:read_output(attempt)['config'] for key,attempt in answer['inputs'].items()}
                configs['generation']=answer['config']
                validation=db.row(select(WorkOutput.config).where(WorkOutput.trace_id==trace_id,WorkOutput.stage=='validation'))
                if validation:configs['validation']=validation['config']
                offline=stage_specs.single_index_config(__import__('app.config',fromlist=['PipelineConfig']).PipelineConfig.model_validate(config),parse=configs.get('parse'),chunking=configs.get('chunking'),embedder=configs.get('embed'))
                config=stage_specs.apply(offline,{key:value for key,value in configs.items() if key in stage_specs.ONLINE})
    hydrated=[{**stage,'input':hydrate(stage.get('input_reference')),'output':hydrate(stage.get('output_reference'))} for stage in stages]
    summary=summarize(hydrated,result,record['question'] if record else '',load_cases(),config)
    summary['config_hash']=(record or {}).get('pipeline_config_hash') or result.get('config_hash'); summary['run_id']=(record or {}).get('run_id'); summary['index_version']=(record or {}).get('index_version') or result.get('index_version')
    summary['work_id']=db.scalar(select(WorkTrace.work_id).where(WorkTrace.trace_id==trace_id))
    if not summary['index_version'] and summary['work_id']:
        from app.storage.models import WorkOutput
        from app.experiments.workbench.records import read_output
        answer=db.row(select(WorkOutput.inputs).where(WorkOutput.trace_id==trace_id,WorkOutput.stage=='generation'))
        attempt=(answer or {}).get('inputs',{}).get('embed')
        if attempt:summary['index_version']=read_output(attempt)['summary'].get('index_version')
    return summary


def list_view(owner,limit=50,offset=0,category='questions',search='',wrong=False,invalid=False,source='all',errors=False):
    cases_by_question={}
    for case in load_cases():
        cases_by_question.setdefault(' '.join(case.get('question','').split()),[]).append(case)

    def enrich_page(rows):
        from app.storage.models import StageTrace, WorkOutput, Artifact
        ids=[row['trace_id'] for row in rows]
        if not ids: return []
        results={trace_id:{} for trace_id in ids}
        # The list needs answers and citation checks, never complete run artifacts
        # (which include every retrieved passage, prompt and vector).
        outputs=db.rows(select(StageTrace.trace_id,StageTrace.stage_name,StageTrace.output_reference).where(
            StageTrace.trace_id.in_(ids),StageTrace.stage_name.in_(['llm_generation','citation_validation'])).order_by(StageTrace.seq))
        paths=[item['output_reference']['artifact'] for item in outputs if isinstance(item.get('output_reference'),dict) and item['output_reference'].get('artifact')]
        artifacts={row['path']:row for row in db.rows(select(Artifact.path,
            func.substr(func.json_extract(Artifact.payload,'$.answer'),1,160).label('answer'),
            func.json_extract(Artifact.payload,'$.status').label('status'),
            func.json_extract(Artifact.payload,'$.citations').label('citations')).where(Artifact.path.in_(paths)))} if paths else {}
        for output in outputs:
            import json
            reference=output['output_reference'] or {}
            value=reference.get('inline') or reference.get('summary') or {}
            if reference.get('artifact') in artifacts:
                value=artifacts[reference['artifact']]
                citations=value.get('citations')
                value={**value,'citations':json.loads(citations) if isinstance(citations,str) else citations or []}
            key=kind(output['stage_name'])
            results[output['trace_id']][key]=value
        work_outputs=db.rows(select(WorkOutput.trace_id,WorkOutput.stage,WorkOutput.summary,
            WorkOutput.payload['rows'].label('rows')).where(WorkOutput.trace_id.in_(ids),WorkOutput.stage.in_(['generation','validation'])))
        for output in work_outputs:
            results[output['trace_id']][output['stage']]={**output['summary'],**({'citations':output['rows'] or []} if output['stage']=='validation' else {})}
        out=[]
        for row in rows:
            question=row.get('question') or ''
            summary=summarize([],results[row['trace_id']],question,cases_by_question.get(' '.join(question.split()),[]))
            out.append({**row,'answer_preview':summary['answer'].splitlines()[0][:160], 'gold_used':summary['gold_used'],
                'verdict':summary['verdict'],'validation':summary['validation'],'validation_text':summary['validation_text'],
                'seconds':float(row.get('total_ms') or 0)/1000})
        return out
    if not wrong and not invalid:
        rows,total=run_records.list_traces(owner,limit=limit,offset=offset,search=search,source=source,errors_only=errors,category=category)
        return {'records':enrich_page(rows),'total':total}
    matched=[]; start=0
    while True:
        checkpoint()
        rows,total=run_records.list_traces(owner,limit=200,offset=start,search=search,source=source,errors_only=errors,category=category)
        for enriched in enrich_page(rows):
            if wrong and enriched['gold_used'] is not False: continue
            if invalid and enriched['validation'] in (None,'valid'): continue
            matched.append(enriched)
        start+=len(rows)
        if not rows or start>=total: break
    return {'records':matched[offset:offset+limit],'total':len(matched)}


def snapshot_configs(config):
    from app.config import PipelineConfig
    from app.pipeline.stages import BY_KEY, templates
    cfg=PipelineConfig.model_validate(config)
    values={row['key']:row['config'] for row in templates(cfg)}
    values['embed']=(config['indexes'][-1].get('embedder') or values['embed'])
    for key in ('parse','chunking','context','prompt','generation'):
        values[key]=config[key]
    for key in ('query','validation'):values[key]={'steps':config.get(key,[])}
    values['query_embedding']=config.get('query_embedding') or values['query_embedding']
    search=config['retrieval'][-1]
    for key in ('dense','bm25'):
        retriever=next((row for row in search['retrievers'] if row['op']==key),None)
        values[key]={'step':{'op':key,'params':{k:v for k,v in retriever.get('params',{}).items() if k!='index'}} if retriever else None}
    values['fusion']={'step':search.get('fuse') or {'op':'rrf'},'top_k':search['top_k']}
    values['rerank']={'step':next((row for row in config.get('post',[]) if row['op'] in BY_KEY['rerank'].choices),None)}
    return values


def open_work(trace_id,owner):
    from sqlalchemy import update
    from app.experiments.workbench import records
    from app.storage.models import RagWork
    from app.pipeline.offline import list_pdfs
    summary=view(trace_id,owner)
    config=summary['config']
    if not config:raise ValueError('이전 실행의 전체 설정이 없어 그대로 열 수 없어요.')
    filenames=list(dict.fromkeys(row['source_file'] for row in [*summary['context'],*summary['citations']] if row.get('source_file')))
    if not filenames and summary.get('index_version'):
        from app.pipeline.index_store import _require_visible_index,load_index
        _require_visible_index(summary['index_version'],owner)
        filenames=list(dict.fromkeys(unit.source_file for unit in load_index(summary['index_version']).units))
    if not filenames:raise ValueError('이 실행의 원본 문서를 찾을 수 없어요.')
    created=records.create(records.WorkRequest(source_files=filenames,question=summary['question'],name='실행 기록에서 가져온 설정'),owner)
    record=records.get_record(created['work_id'],owner)
    state={**record['state'],'base':config,'configs':snapshot_configs(config)}
    db.execute(update(RagWork).where(RagWork.work_id==created['work_id'],RagWork.owner==owner).values(state=state))
    return {**records.get_work(created['work_id'],owner),'stage':summary['diagnosis']['option'] or 'parse',
            'note':'단계별 작업은 마지막 검색 계층에서 설정을 살펴봐요. 원래 실행을 그대로 재현하려면 실행 기록의 다시 실행을 눌러 주세요.'}


def rerun(trace_id,owner,key):
    from app.config import PipelineConfig
    from app.pipeline.online import run_query
    summary=view(trace_id,owner)
    if not summary['index_version'] or not summary['config'] or not summary['question']:
        raise ValueError('같은 질문을 실행할 색인과 설정이 남아 있지 않아요.')
    return run_query(summary['question'],PipelineConfig.model_validate(summary['config']),summary['index_version'],created_by=owner,generate=True,openai_api_key=key)
