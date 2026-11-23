"""파이프라인 설정: 연산자 목록, 기본 설정·프리셋, 설정 검사, LLM 모델 목록, 단계 캐시."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ValidationError

from app import operators
from app.api.deps import OpenAIKey
from app.config import PipelineConfig, baseline_config
from app.evaluation.dataset import list_datasets
from app.pipeline import presets, resolve
from app.storage import cache
from app.storage.model_catalog import openai_model_catalog

router = APIRouter()


@router.get("/operators")
def operator_catalog() -> dict:
    """등록된 연산자(기법) 목록과 칸 설명. 화면은 이것으로 '단계 추가' 목록과 파라미터 폼을 그린다."""
    return {"slots": operators.slots(), "operators": operators.catalog()}


@router.get("/config/default")
def default_config() -> dict:
    return baseline_config().model_dump()


@router.get("/config/schema")
def config_schema() -> dict:
    """파이프라인 설정의 JSON Schema."""
    return PipelineConfig.model_json_schema()


class PresetRequest(BaseModel):
    config: dict[str, Any] = {}


@router.post("/config/presets")
def config_presets(req: PresetRequest) -> list[dict]:
    """프리셋 구조를 지금 편집 중인 설정(파싱·임베딩·생성 값은 유지)에 적용한 결과. 설정이 비었거나 틀리면 기본 설정 기준."""
    try:
        base = PipelineConfig.model_validate(req.config) if req.config else baseline_config()
    except (ValidationError, ValueError):
        base = baseline_config()
    return presets.presets(base)


class ResolveRequest(BaseModel):
    config: dict[str, Any] = {}
    quick: dict[str, Any] | None = None
    index_version: str | None = None  # 주면 인덱스 부분을 그 인덱스의 것으로 맞춘다 (질의 실행 화면)
    scope: resolve.Scope = "all"      # offline: 인덱스 부분만 편집 중 / chunking: 청킹 계층만 편집 중


@router.post("/config/resolve")
def resolve_config(req: ResolveRequest) -> dict:
    """편집 중인 설정의 검사 결과. 잘못된 설정도 오류가 아니라 결과이므로 200 으로 {ok: false, errors} 를 준다."""
    return resolve.resolve(req.config, quick=req.quick, index_version=req.index_version, scope=req.scope)


@router.get("/llm/models")
def llm_models(response: Response, key: OpenAIKey = None) -> dict:
    """실행에 쓸 API 키·주소로 볼 수 있는 모델 목록 (하루 동안 보관)."""
    response.headers["Cache-Control"] = "no-store"
    return openai_model_catalog(openai_api_key=key)


@router.post("/llm/models/refresh")
def refresh_llm_models(response: Response, key: OpenAIKey = None) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return openai_model_catalog(openai_api_key=key, refresh=True)


@router.get("/datasets")
def datasets() -> list[str]:
    return list_datasets()


@router.get("/cache")
def cache_stats() -> dict:
    """단계별 캐시 항목 수·크기·적중 수·아낀 시간·비용."""
    stages = cache.stats()
    return {"stages": stages, "total": {
        "entries": sum(s["entries"] or 0 for s in stages), "bytes": sum(s["bytes"] or 0 for s in stages),
        "hits": sum(s["hits"] or 0 for s in stages), "saved_ms": round(sum(s["saved_ms"] or 0 for s in stages), 1),
        "saved_cost": round(sum(s["saved_cost"] or 0 for s in stages), 6)}}


@router.delete("/cache")
def cache_clear(stage: str | None = None) -> dict:
    """캐시 비우기. stage 를 주면 그 단계만. (인덱스 자체는 지우지 않는다)"""
    if stage is not None and stage not in cache.STAGES:
        raise HTTPException(422, f"캐시 단계는 {', '.join(cache.STAGES)} 중 하나입니다.")
    return {"stage": stage, "deleted": cache.clear(stage)}


