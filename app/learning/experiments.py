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
    return {'records':visible,'total':len(records),'best':best['experiment_id'] if best else None}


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
