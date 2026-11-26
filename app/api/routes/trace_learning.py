import time
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from app.api.deps import OpenAIKey, Owner, http_errors
from app.cancellation import deadline_scope
from app.api.routes.learning import body
from app.learning import traces
router=APIRouter(prefix="/learning")

@router.get('/traces/{trace_id}')
def trace_learning(trace_id: str, owner: Owner):
    with http_errors():
        with deadline_scope(time.monotonic()+15):
            return traces.view(trace_id,owner)


@router.get('/trace-list')
def trace_list(owner:Owner,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),category:str=Query('questions',pattern='^(questions|work)$'),search:str=Query('',max_length=240),wrong:bool=False,invalid:bool=False,source:str=Query('all',pattern='^(all|manual|submission|work|experiment|index)$'),errors_only:bool=False):
    with http_errors():
        with deadline_scope(time.monotonic()+30):
            return traces.list_view(owner,limit,offset,category,search,wrong,invalid,source,errors_only)


@router.post('/traces/{trace_id}/work')
def trace_work(trace_id:str,owner:Owner):
    with http_errors():
        return traces.open_work(trace_id,owner)


@router.post('/traces/{trace_id}/rerun')
def rerun_trace(trace_id:str,owner:Owner,key:OpenAIKey=None):
    with http_errors():
        with deadline_scope(time.monotonic()+50):
            return traces.rerun(trace_id,owner,key)
