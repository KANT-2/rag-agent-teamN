import time
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from app.api.deps import OpenAIKey, Owner, http_errors
from app.cancellation import deadline_scope
from app.api.routes.learning import body
from app.learning import embedding
router=APIRouter(prefix="/learning")

class ExploreRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    index_version: str | None = Field(None,min_length=1,max_length=120)
    source_kind: str | None = Field(None,max_length=24)
    record_id: str | None = Field(None,max_length=120)
    index: str | None = Field(None,max_length=64)
    query: str = Field('',max_length=2000)
    selected: int = Field(0,ge=0,lt=2000)
    confirm_cost: bool = False


@router.post('/map')
async def meaning_map(request:Request,owner:Owner,key:OpenAIKey=None):
    from starlette.concurrency import run_in_threadpool
    with http_errors():
        req=await body(request,ExploreRequest)
        def compute():
            with deadline_scope(time.monotonic()+45):
                return embedding.map_view(req.index_version,owner,req.index,req.query,req.selected,req.confirm_cost,key,req.source_kind,req.record_id)
        return await run_in_threadpool(compute)


@router.post('/words')
async def meaning_words(request:Request,owner:Owner,key:OpenAIKey=None):
    from starlette.concurrency import run_in_threadpool
    with http_errors():
        req=await body(request,ExploreRequest)
        def compute():
            with deadline_scope(time.monotonic()+60):
                return embedding.word_view(req.index_version,owner,req.index,req.query,req.confirm_cost,key,req.source_kind,req.record_id)
        return await run_in_threadpool(compute)


