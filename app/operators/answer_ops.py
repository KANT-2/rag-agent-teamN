"""문맥 구성 (context) · 프롬프트 (prompt) · 답변 생성 (generate) · 검증 (validate) 연산자."""
from __future__ import annotations

from functools import partial
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.config import estimate_llm_cost, get_settings
from app.core.generation.context import assemble_context
from app.core.generation.prompts import build_messages, format_context
from app.core.generation.providers import get_provider
from app.core.validation.citations import validate
from app.operators import operator
from app.policies.manual_questions import has_multiple_requirements
from app.policies.prompt_templates import (
    CONDITION_CHECK,
    DOCUMENT_LLM_ONLY_SYSTEM,
    DOCUMENT_SYSTEM_PROMPTS,
    DOCUMENT_USER_TEMPLATE,
    RAG_USER_TEMPLATE,
    SYSTEM_PROMPTS,
)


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
    from app.pipeline.page_boundaries import split_page_contexts

    records, excluded = assemble_context(hits, ctx.idx.by_id, top_k=p.top_k, max_tokens=p.max_tokens,
                                        order=p.order, dedupe=p.dedupe)
    return split_page_contexts(records, ctx.idx), excluded


# ---------------------------------------------------------------------------
# 프롬프트
# ---------------------------------------------------------------------------
class ManualParams(BaseModel):
    version: str = Field("v1", title="프롬프트 버전",
                         json_schema_extra={"enum": sorted(SYSTEM_PROMPTS), "x-prompt-text": SYSTEM_PROMPTS})
    check_conditions: bool = Field(False, title="복합 질문의 모델·조건별 결론 확인",
                                   exclude_if=lambda value: not value)
    compact_scope: bool = Field(False, title="복합 질문에서 대상 모델만 적용 범위에 표시",
                                exclude_if=lambda value: not value)

    @field_validator("version")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in SYSTEM_PROMPTS:
            raise ValueError(f"없는 프롬프트 버전 (가능: {', '.join(sorted(SYSTEM_PROMPTS))})")
        return v


@operator("prompt", "manual_qa", "매뉴얼 Q&A (등록된 버전)", ManualParams,
          "등록된 매뉴얼 지시문 버전을 씁니다. 근거마다 [C1] 같은 인용 라벨을 붙입니다.")
def manual_qa(question: str, records: list, p: ManualParams, ctx) -> tuple[list[dict], dict]:
    system = SYSTEM_PROMPTS[p.version]
    models = ctx.query.detected_models
    multiple = (p.check_conditions or p.compact_scope) and has_multiple_requirements(question, models)
    if p.check_conditions and multiple:
        system += "\n" + CONDITION_CHECK
    formatter = partial(format_context, target_models=models) if p.compact_scope and multiple and models else None
    return build_messages(question, records, system=system, mode=ctx.mode,
                          target_models=models, context_formatter=formatter)


class DocumentPromptParams(BaseModel):
    version: str = Field("v1", title="문서 프롬프트 버전",
                         json_schema_extra={"enum": sorted(DOCUMENT_SYSTEM_PROMPTS),
                                            "x-prompt-text": DOCUMENT_SYSTEM_PROMPTS})
    language: str = Field("", max_length=80, title="답변 언어", exclude_if=lambda value: not value,
                          description="비우면 질문에서 요청한 언어, 없으면 질문의 언어를 따릅니다.")

    @field_validator("version")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in DOCUMENT_SYSTEM_PROMPTS:
            raise ValueError(f"없는 문서 프롬프트 버전 (가능: {', '.join(sorted(DOCUMENT_SYSTEM_PROMPTS))})")
        return value


def _document_context(records: list) -> tuple[str, dict[str, str]]:
    return format_context(records, section_label="Section", scope_label="Applicable entities",
                          unknown_scope="Unspecified")


@operator("prompt", "document_qa", "일반 문서 Q&A", DocumentPromptParams,
          "제품, 업무, 연구 문서의 범위·표·단위·상충하는 근거를 확인하고 질문 언어로 답합니다.")
def document_qa(question: str, records: list, p: DocumentPromptParams, ctx) -> tuple[list[dict], dict]:
    suffix = f"\nConfigured response language: {p.language}." if p.language else ""
    return build_messages(question, records, system=DOCUMENT_SYSTEM_PROMPTS[p.version] + suffix,
                          mode=ctx.mode, target_models=ctx.query.detected_models,
                          user_template=DOCUMENT_USER_TEMPLATE,
                          llm_only_system=DOCUMENT_LLM_ONLY_SYSTEM + suffix,
                          target_label="Question entities", context_formatter=_document_context)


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
    return build_messages(question, records, system=p.system, mode=ctx.mode,
                          target_models=ctx.query.detected_models, user_template=p.user_template)


# ---------------------------------------------------------------------------
# 답변 생성
# ---------------------------------------------------------------------------
class GenParams(BaseModel):
    model: str = Field("", title="LLM 모델", description="OpenAI 호환 API 의 모델 이름 (Mock 은 기록용)")
    temperature: float | None = Field(0.0, ge=0, le=2, title="temperature", description="비우면 요청에 넣지 않습니다(모델 기본값).")
    max_output_tokens: int = Field(800, ge=1, le=32000, title="최대 출력 토큰",
                                   description="모델의 추론 토큰과 답변 토큰을 합한 요청 한도입니다.")
    retry_without_reasoning: bool = Field(
        False, title="빈 답변이면 추론 없이 재시도",
        description="추론 모델이 출력 한도를 추론에 모두 써서 답변이 비면, 같은 한도로 추론을 끄고 한 번 더 요청합니다.")


def _generate(name: str):
    def fn(messages: list[dict], p: GenParams, ctx) -> dict[str, Any]:
        base_url, api_key = get_settings().openai_endpoint(ctx.openai_api_key)
        provider = get_provider(name, api_key=api_key, base_url=base_url)
        r = provider.generate(messages, p.model, p.temperature, p.max_output_tokens,
                              retry_without_reasoning=p.retry_without_reasoning)
        return {"text": r.text, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                "latency_ms": r.latency_ms, "request": r.request, "notes": r.notes, "raw": r.raw,
                "http_attempts": r.http_attempts,
                "cost_usd": estimate_llm_cost(p.model, r.input_tokens, r.output_tokens)}
    return fn


# 캐시 키 = (칸, 연산자, 파라미터, 메시지) + OpenAI 는 실행 키·주소 범위 (실행기가 provider_scoped 를 보고 붙인다)
operator("generate", "openai", "OpenAI 호환 API", GenParams, "Chat Completions API 로 답변을 만듭니다.",
         cache="llm_generation", trace_name="llm_generation", provider_scoped=True)(_generate("openai"))
operator("generate", "mock", "Mock (테스트용)", GenParams, "첫 근거를 인용하는 결정적 가짜 답변. 비용 0.",
         cache="llm_generation", trace_name="llm_generation")(_generate("mock"))


# ---------------------------------------------------------------------------
# 검증
# ---------------------------------------------------------------------------
class CitationParams(BaseModel):
    allow_partial_items: bool = Field(False, title="항목별 보류 허용", exclude_if=lambda value: not value,
        description="항목별 출처가 있고 마지막 줄에 미제공 항목을 표시한 답변을 검사합니다.")
    check_pages: bool = Field(True, title="페이지 일치 검사", exclude_if=lambda value: value)
    check_models: bool = Field(True, title="모델 적용성 검사", exclude_if=lambda value: value)


@operator("validate", "citations", "인용 검증", CitationParams,
          "답변의 [C1] 같은 인용이 실제 문맥에 있는지, 질문 모델에 맞는지 확인합니다.", trace_name="citation_validation")
def citations(answer: str, labels: dict, records: list, p: CitationParams, ctx):
    return validate(answer, labels, records, ctx.query.detected_models if p.check_models else None,
                    check_pages=p.check_pages, allow_partial_items=p.allow_partial_items)
