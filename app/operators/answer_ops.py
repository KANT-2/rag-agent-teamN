"""문맥 구성 (context) · 프롬프트 (prompt) · 답변 생성 (generate) · 검증 (validate) 연산자."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.config import estimate_llm_cost, get_settings
from app.core.generation.context import assemble_context
from app.core.generation.prompts import (
    LLM_ONLY_SYSTEM,
    RAG_USER_TEMPLATE,
    SYSTEM_PROMPTS,
    build_messages,
    format_context,
)
from app.core.generation.providers import get_provider
from app.core.validation.citations import validate
from app.operators import operator


# ---------------------------------------------------------------------------
# 문맥 구성
# ---------------------------------------------------------------------------
class BudgetParams(BaseModel):
    top_k: int = Field(5, ge=1, le=50, title="문맥 청크 수")
    max_tokens: int = Field(3000, ge=1, le=100000, title="문맥 최대 토큰")
    order: Literal["relevance", "document"] = Field("relevance", title="문맥 순서",
                                                    description="relevance는 검색 순위, document는 원문 순서를 따릅니다.")
    dedupe: bool = Field(True, title="중복 제거", description="같은 청크, 또는 다른 청크에 통째로 들어 있는 청크를 뺍니다.")


@operator("context", "budget", "개수·토큰 예산으로 고르기", BudgetParams,
          "중복을 빼고, 개수와 토큰 예산 안에서 앞 순위부터 넣습니다.")
def budget(hits, p: BudgetParams, ctx) -> tuple[list, list]:
    return assemble_context(hits, ctx.idx.by_id, top_k=p.top_k, max_tokens=p.max_tokens, order=p.order,
                            dedupe=p.dedupe)


# ---------------------------------------------------------------------------
# 프롬프트
# ---------------------------------------------------------------------------
class ManualParams(BaseModel):
    version: str = Field("v1", title="프롬프트 버전",
                         json_schema_extra={"enum": sorted(SYSTEM_PROMPTS), "x-prompt-text": SYSTEM_PROMPTS})

    @field_validator("version")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in SYSTEM_PROMPTS:
            raise ValueError(f"없는 프롬프트 버전 (가능: {', '.join(sorted(SYSTEM_PROMPTS))})")
        return v


@operator("prompt", "manual_qa", "매뉴얼 Q&A (등록된 버전)", ManualParams,
          "코드에 등록된 지시문(app/core/generation/prompts.py)을 씁니다. 근거마다 [C1] 같은 인용 라벨을 붙입니다.")
def manual_qa(question: str, records: list, p: ManualParams, ctx) -> tuple[list[dict], dict]:
    return build_messages(question, records, p.version, ctx.mode, ctx.query.detected_models)


class CustomPromptParams(BaseModel):
    system: str = Field(SYSTEM_PROMPTS["v1"], title="시스템 지시문", json_schema_extra={"x-widget": "textarea"})
    user_template: str = Field(RAG_USER_TEMPLATE, title="사용자 메시지 틀",
                               description="{context}는 근거, {question}은 질문, {models}는 모델명으로 바뀝니다.",
                               json_schema_extra={"x-widget": "textarea"})

    @field_validator("user_template")
    @classmethod
    def _has_question(cls, v: str) -> str:
        if "{question}" not in v:
            raise ValueError("{question} 자리가 있어야 합니다")
        try:
            v.format(context="", question="", models="")
        except (KeyError, IndexError, ValueError) as exc:
            raise ValueError(f"틀 오류: {exc} (중괄호를 글자로 쓰려면 {{ }} 로 두 번)") from None
        return v


@operator("prompt", "custom", "직접 쓴 지시문", CustomPromptParams, "지시문과 메시지 틀을 화면에서 직접 씁니다.")
def custom(question: str, records: list, p: CustomPromptParams, ctx) -> tuple[list[dict], dict]:
    if ctx.mode == "llm_only":
        return [{"role": "system", "content": LLM_ONLY_SYSTEM}, {"role": "user", "content": question}], {}
    ctx_text, labels = format_context(records or [])
    models = ctx.query.detected_models
    user = p.user_template.format(context=ctx_text or "(검색된 근거 없음)", question=question,
                                  models=f"질문 대상 모델: {', '.join(models)}\n" if models else "")
    return [{"role": "system", "content": p.system}, {"role": "user", "content": user}], labels


# ---------------------------------------------------------------------------
# 답변 생성
# ---------------------------------------------------------------------------
class GenParams(BaseModel):
    model: str = Field("", title="LLM 모델", description="비우면 서버의 OPENAI_MODEL")
    temperature: float | None = Field(0.0, ge=0, le=2, title="temperature", description="비우면 요청에 넣지 않습니다(모델 기본값).")
    max_output_tokens: int = Field(800, ge=1, le=32000, title="최대 출력 토큰",
                                   description="모델의 추론 토큰과 답변 토큰을 합한 요청 한도입니다.")

    @field_validator("model", mode="before")
    @classmethod
    def _default_model(cls, v: str | None) -> str:
        # 빈 값이면 서버 기본 모델로 채운다 → 실제로 쓴 모델명이 설정·해시에 남는다
        return v or get_settings().openai_model


def _gen_key(name: str):
    def key(messages: list[dict], p: GenParams, ctx) -> tuple:
        parts = (messages, name, p.model, p.temperature, p.max_output_tokens)
        if name == "openai":  # 다른 키·주소로 받은 응답을 섞어 쓰지 않는다
            parts = (*parts, get_settings().openai_cache_scope(ctx.openai_api_key))
        return parts
    return key


def _generate(name: str):
    def fn(messages: list[dict], p: GenParams, ctx) -> dict[str, Any]:
        base_url, api_key = get_settings().openai_endpoint(ctx.openai_api_key)
        provider = get_provider(name, api_key=api_key, base_url=base_url)
        r = provider.generate(messages, p.model, p.temperature, p.max_output_tokens)
        return {"text": r.text, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                "latency_ms": r.latency_ms, "request": r.request, "notes": r.notes, "raw": r.raw,
                "cost_usd": estimate_llm_cost(p.model, r.input_tokens, r.output_tokens)}
    return fn


operator("generate", "openai", "OpenAI 호환 API", GenParams, "Chat Completions API 로 답변을 만듭니다.",
         cache="llm_generation", trace_name="llm_generation", cache_key=_gen_key("openai"))(_generate("openai"))
operator("generate", "mock", "Mock (테스트용)", GenParams, "첫 근거를 인용하는 결정적 가짜 답변. 비용 0.",
         cache="llm_generation", trace_name="llm_generation", cache_key=_gen_key("mock"))(_generate("mock"))


# ---------------------------------------------------------------------------
# 검증
# ---------------------------------------------------------------------------
class CitationParams(BaseModel):
    check_pages: bool = Field(True, title="페이지 일치 검사", exclude_if=lambda value: value)
    check_models: bool = Field(True, title="모델 적용성 검사", exclude_if=lambda value: value)


@operator("validate", "citations", "인용 검증", CitationParams,
          "답변의 [C1] 같은 인용이 실제 문맥에 있는지, 질문 모델에 맞는지 확인합니다.", trace_name="citation_validation")
def citations(answer: str, labels: dict, records: list, p: CitationParams, ctx):
    return validate(answer, labels, records, ctx.query.detected_models if p.check_models else None,
                    check_pages=p.check_pages)
