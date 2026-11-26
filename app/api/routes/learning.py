"""Bounded, authenticated learning requests. Automatic requests cannot spend money."""
import time
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import OpenAIKey, Owner, http_errors
from app.api.http import read_body
from app.cancellation import DeadlineExceeded, deadline_scope
from app.learning import examples

router=APIRouter(prefix='/learning')


async def body(request: Request, model):
    raw=await read_body(request,65536)
    if raw is None:
        raise HTTPException(413,'예시 입력은 64KB 안으로 보내 주세요.')
    return model.model_validate_json(raw)


@router.post('/examples')
async def compare_examples(request: Request, owner: Owner, key: OpenAIKey=None):
    from starlette.concurrency import run_in_threadpool
    with http_errors():
        req=await body(request,examples.ExampleRequest)
        def compute():
            try:
                with deadline_scope(time.monotonic()+ (50 if req.execute else 12)):
                    return examples.compare(req,owner,key)
            except DeadlineExceeded:
                raise HTTPException(504,'예시 계산이 오래 걸려 멈췄어요. 더 작은 문서나 설정으로 다시 해 보세요.') from None
        return await run_in_threadpool(compute)


@router.get('/journey')
def result_journey(owner: Owner, stage: str='embedding', kind: str='version', record_id: str='', trace_id: str | None=None):
    from app.learning.journey import journey
    from sqlalchemy.exc import NoResultFound
    with http_errors():
        if len(record_id)>300 or (trace_id and len(trace_id)>100):raise ValueError('결과 주소가 너무 길어요.')
        try:
            result=journey(stage,kind,record_id,owner,trace_id=trace_id)
            return {'available':bool(result.get('lineage')),**result}
        except (NoResultFound,FileNotFoundError):
            # Optional teaching metadata may be absent in old or deleted results.
            # An inaccessible result has the same empty shape, without owner data.
            return {'available':False,'counts':{},'documents':[],'lineage':[],'current':None,'changes':[]}


@router.get('/journey/compare')
def compare_result_versions(owner: Owner, stage: str, kind: str, record_id: str, previous_kind: str, previous_id: str):
    from app.learning.journey import journey,setting_diff
    with http_errors():
        current=journey(stage,kind,record_id,owner)
        previous=journey(stage,previous_kind,previous_id,owner)
        return {'current':current,'previous':previous,'changes':setting_diff(previous['current']['config'],current['current']['config']),
                'deltas':{key:current['counts'][key]-value for key,value in previous['counts'].items() if isinstance(value,(int,float)) and isinstance(current['counts'].get(key),(int,float))}}


@router.get('/experiments/{exp_id}/history')
def experiment_learning_history(exp_id: str, owner: Owner):
    from app.learning.experiments import history
    with http_errors():return history(exp_id)


@router.post('/traces/{trace_id}/experiment')
def trace_experiment(trace_id: str, owner: Owner):
    from app.learning.experiments import from_trace
    with http_errors():return from_trace(trace_id,owner)


@router.get('/experiments/{exp_id}/insights')
def experiment_insights(exp_id: str, owner: Owner, comparison: str | None=None):
    from app.learning.experiments import insights
    with http_errors():return insights(exp_id,owner,comparison)
