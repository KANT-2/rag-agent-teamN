"""Small experiment learning views; use persisted attempts, never synthesize measurements."""
from __future__ import annotations
from sqlalchemy import select
from app.storage import db
from app.storage.models import Experiment
from app.experiments import runner


def history(exp_id):
    base=runner.get_experiment(exp_id)
    rows=db.rows(select(Experiment).where(Experiment.dataset_version==base['dataset_version']).order_by(Experiment.created_at,Experiment.experiment_id))
    questions=(base.get('notes') or {}).get('questions')
    records=[]
    for row in rows:
        if row['dataset_name']!=base['dataset_name'] or (row.get('notes') or {}).get('questions')!=questions:continue
        summary=row.get('summary') or {};n=summary.get('n_retrieval_scored',summary.get('n_questions'))
        hit=summary.get('hit@5') if row['status']=='done' and not summary.get('n_errors') and n else None
        records.append({'experiment_id':row['experiment_id'],'parent_experiment_id':row['parent_experiment_id'],'name':row['name'],
                        'created_at':row['created_at'],'owner':row['owner'],'status':row['status'],'hit5':hit,'n':n,
                        'changes':row.get('changed_fields') or {},'purpose':row.get('purpose'),'hypothesis':row.get('hypothesis')})
    visible=records[-200:]
    scored=[row for row in visible if row['hit5'] is not None]
    best=max(scored,key=lambda row:row['hit5']) if scored else None
    return {'experiment_id':exp_id,'records':visible,'total':len(records),'best':best['experiment_id'] if best else None}


def from_trace(trace_id,owner):
    from app.learning.traces import view
    from app.learning.journey import journey
    from app.config import PipelineConfig
    summary=view(trace_id,owner)
    if not summary.get('config') or not summary.get('question'):raise ValueError('질문과 설정이 남은 실행 기록에서 시작해 주세요.')
    documents=journey('embedding','index','',owner,trace_id=trace_id)['documents']
    if not documents:raise ValueError('사용한 문서를 확인한 뒤 다시 시도해 주세요.')
    exp_id=runner.create_experiment('실행 기록에서 이어가는 실험',owner,PipelineConfig.model_validate(summary['config']),
                                   '직접 입력',questions=[summary['question']],generate=True,
                                   extra_notes={'documents':documents,'trace_source':trace_id})
    return {'experiment':runner.get_experiment(exp_id)}


def interpretation(current,previous=None):
    a=current.get('summary') or {};b=(previous or {}).get('summary') or {}
    n=a.get('n_retrieval_scored',a.get('n_questions'))
    other_n=b.get('n_retrieval_scored',b.get('n_questions'))
    same=bool(previous and current.get('dataset_version')==previous.get('dataset_version') and current.get('dataset_name')==previous.get('dataset_name')
              and (current.get('notes') or {}).get('questions')==(previous.get('notes') or {}).get('questions'))
    if current.get('status')!='done' or not previous or previous.get('status')!='done' or not same or not n or n!=other_n or a.get('n_errors') or b.get('n_errors') or a.get('hit@5') is None or b.get('hit@5') is None:
        return {'state':'unknown','quality':'같은 질문 세트의 채점 완료 결과가 있어야 개선을 판단할 수 있어요.','tradeoffs':[],'delta':None}
    delta=round(n*a['hit@5'])-round(n*b['hit@5'])
    def tokens(summary):
        values=[summary.get('input_tokens_avg'),summary.get('output_tokens_avg')]
        return sum(values) if all(isinstance(value,(int,float)) for value in values) else None
    old_tokens,new_tokens=tokens(b),tokens(a)
    token_ratio=new_tokens/old_tokens if old_tokens and new_tokens is not None else None
    cost_delta=(a['cost_avg_usd']-b['cost_avg_usd'])*100 if a.get('cost_avg_usd') is not None and b.get('cost_avg_usd') is not None else None
    old_time=b.get('latency_avg_ms');new_time=a.get('latency_avg_ms')
    time_ratio=new_time/old_time if old_time and new_time is not None else None
    increased=bool((token_ratio and token_ratio>1.05) or (cost_delta is not None and cost_delta>0) or (time_ratio and time_ratio>1.05))
    known=cost_delta is not None
    state='revert' if delta<0 else 'decide' if delta>0 and (increased or not known) else 'good' if delta>0 else 'same'
    quality=f'정답 근거를 {delta}개 더 찾았어요.' if delta>0 else f'정답 근거를 {abs(delta)}개 덜 찾았어요. 이전 설정으로 되돌리는 것을 추천해요.' if delta<0 else '정답 근거를 찾은 질문 수가 같아요.'
    tradeoffs=[]
    if token_ratio is not None:tradeoffs.append(f'토큰은 이전의 {token_ratio:.2f}배를 썼어요.')
    else:tradeoffs.append('토큰 사용량 기록이 없어 토큰 증감을 단정하지 않아요.')
    if cost_delta is not None:tradeoffs.append(f'질문 100개당 약 ${abs(cost_delta):.4f} {"더 들어요" if cost_delta>0 else "덜 들어요" if cost_delta<0 else "차이가 없어요"}.')
    else:tradeoffs.append('비용 기록이 없어 금액 차이는 아직 몰라요.')
    if time_ratio is not None:tradeoffs.append(f'걸린 시간은 이전의 {time_ratio:.2f}배예요.')
    if state=='decide':tradeoffs.append('품질과 비용·시간을 함께 보고 이 변화가 필요한지 판단해 주세요.')
    return {'state':state,'quality':quality,'tradeoffs':tradeoffs,'delta':delta,'token_ratio':token_ratio,'cost_per_100_delta':cost_delta}


def insights(exp_id,owner,comparison=None):
    from app.learning.traces import view
    current=runner.get_experiment(exp_id)
    previous=runner.get_experiment(comparison or current['parent_experiment_id']) if comparison or current['parent_experiment_id'] else None
    losses={};inspected=unknown=0
    results=runner.experiment_results(exp_id)
    for result in results[:500]:
        if not result.get('trace_id'):unknown+=1;continue
        try:detail=view(result['trace_id'],owner)
        except Exception as exc:
            from sqlalchemy.exc import NoResultFound
            if isinstance(exc,(NoResultFound,FileNotFoundError)):unknown+=1;continue
            raise
        inspected+=1
        failed=detail['diagnosis']['first_failure']
        if not detail.get('gold'):unknown+=1
        if failed:
            losses.setdefault(failed,[]).append({'question':detail['question'],'trace_id':result['trace_id'],'option':detail['diagnosis']['option']})
    return {'experiment_id':exp_id,'hypothesis':current.get('hypothesis'),'interpretation':interpretation(current,previous),
            'losses':[{'stage':stage,'count':len(questions),'questions':questions} for stage,questions in sorted(losses.items(),key=lambda item:-len(item[1]))],
            'inspected':inspected,'unjudged':unknown,'total':len(results),'sample_limit':500,
            'suggestions':suggestions(current,losses) if current['status']=='failed' or losses or interpretation(current,previous)['state'] in {'revert','decide'} else []}


def suggestions(current,losses):
    from app.config import PipelineConfig
    cfg=PipelineConfig.from_yaml_str(current['config_yaml']).model_dump()
    out=[]
    retrievers=cfg['retrieval'][-1]['retrievers']
    search=next((item for item in retrievers if item['op'] in {'dense','bm25'}),None)
    if search:
        before=search.get('params',{}).get('top_k') or cfg['retrieval'][-1]['top_k'];after=min(500,before+20)
        if after!=before:out.append({'stage':search['op'],'patch':{'top_k':after},'label':f'먼저 고를 조각 수 {before} → {after}개로 다시',
                                    'reason':'후보를 더 살려 보면서 정답 근거가 들어오는지 확인해요. 속도는 느려질 수 있어요.'})
    before=cfg['context'].get('params',{}).get('max_tokens',3000);after=min(100000,before*2)
    if before!=after:out.append({'stage':'context','patch':{'max_tokens':after},'label':f'근거 길이 한도 {before} → {after}로 다시',
                                'reason':'정답 근거가 길이 한도 때문에 빠졌는지 확인해요. 토큰은 더 쓸 수 있어요.'})
    return out[:3]
