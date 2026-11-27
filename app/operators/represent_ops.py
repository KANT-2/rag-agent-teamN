"""인덱스 표현 연산자 (slot="represent"). 청크 → 색인할 텍스트 (임베딩·BM25 입력)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import get_settings
from app.core.generation.providers import get_provider
from app.operators import operator
from app.schemas.models import Chunk

DEFAULT_SUMMARY_PROMPT = ("다음은 프린터 매뉴얼의 한 부분입니다. 검색에 쓸 수 있게 3문장 이내로 요약하세요. "
                          "다루는 기능·절차·오류 코드와 적용 모델명을 빠뜨리지 마세요.")


def section_path_text(c: Chunk, tail: int = 0) -> str:
    """'장 > 절 > 항'. tail 이 있으면 경로 끝에서 그만큼만."""
    return " > ".join(c.section_path[-tail:] if tail else c.section_path)


def _prefix(c: Chunk, section_path: bool, tail: int, models: bool) -> str:
    lines = []
    if section_path and c.section_path:
        lines.append(section_path_text(c, tail))
    if models and c.applicable_models:
        lines.append("적용 모델: " + ", ".join(c.applicable_models))
    return "\n".join(lines)


class TextParams(BaseModel):
    section_path: bool = Field(True, title="섹션 경로 붙이기", description="'장 > 절 > 항' 을 본문 앞에 붙입니다.")
    path_tail: int = Field(0, ge=0, le=6, title="경로 끝 단계 수", description="0이면 전체 경로를 넣습니다. 1 이상이면 경로 끝에서 입력한 단계만큼 넣습니다.")
    models: bool = Field(False, title="적용 모델 붙이기", description="'적용 모델: …' 줄을 앞에 붙입니다 (모델명 질문에 유리).")
    max_chars: int = Field(0, ge=0, le=100000, title="최대 글자 수", description="0이면 자르지 않습니다.")


@operator("represent", "text", "본문 (+섹션 경로)", TextParams, "청크 본문을 그대로 색인합니다.")
def text(units: list[Chunk], p: TextParams, ctx: Any = None) -> list[str]:
    out = []
    for c in units:
        head = _prefix(c, p.section_path, p.path_tail, p.models)
        t = (head + "\n" + c.passage) if head else c.passage
        out.append(t[:p.max_chars] if p.max_chars else t)
    return out


class TitleParams(BaseModel):
    path_tail: int = Field(0, ge=0, le=6, title="경로 끝 단계 수", description="0이면 전체 경로를 넣습니다. 1 이상이면 경로 끝에서 입력한 단계만큼 넣습니다.")
    models: bool = Field(False, title="적용 모델 붙이기")


@operator("represent", "title", "제목(섹션 경로)만", TitleParams,
          "섹션 경로만 색인합니다. 목차로 고르는 1단계 검색(toc_routed)에 씁니다.")
def title(units: list[Chunk], p: TitleParams, ctx: Any = None) -> list[str]:
    return [_prefix(c, True, p.path_tail, p.models) or c.passage[:80] for c in units]


class LeadParams(BaseModel):
    chars: int = Field(300, ge=20, le=20000, title="앞부분 글자 수")
    section_path: bool = Field(True, title="섹션 경로 붙이기")
    models: bool = Field(False, title="적용 모델 붙이기")


@operator("represent", "lead", "제목 + 앞부분", LeadParams, "섹션 경로와 본문 앞부분만 색인합니다 (긴 부모 청크 요약 대용).")
def lead(units: list[Chunk], p: LeadParams, ctx: Any = None) -> list[str]:
    out = []
    for c in units:
        head = _prefix(c, p.section_path, 0, p.models)
        out.append(((head + "\n") if head else "") + c.passage[:p.chars])
    return out


class SummaryParams(BaseModel):
    provider: Literal["openai", "mock"] = Field("openai", title="LLM 공급자")
    model: str = Field("", title="LLM 모델", description="OpenAI 호환 API 의 모델 이름 (Mock 은 기록용)")
    prompt: str = Field(DEFAULT_SUMMARY_PROMPT, title="요약 지시문", json_schema_extra={"x-widget": "textarea"})
    max_input_chars: int = Field(6000, ge=100, le=100000, title="LLM 에 넣을 최대 글자 수")
    max_output_tokens: int = Field(200, ge=16, le=4000, title="요약 최대 토큰")
    section_path: bool = Field(True, title="섹션 경로 붙이기", description="요약 앞에 섹션 경로를 붙여 색인합니다.")


@operator("represent", "llm_summary", "LLM 요약", SummaryParams,
          "청크마다 LLM 으로 요약을 만들어 색인합니다 (요약 인덱스). 청크 수만큼 LLM 을 부르므로 비용이 듭니다. 요약은 캐시됩니다.",
          cache="summary", provider_scoped=lambda p: p.provider == "openai")
def llm_summary(units: list[Chunk], p: SummaryParams, ctx: Any) -> list[str]:
    """청크마다 요약을 캐시에서 찾거나 만든다. 청크 단위로 캐시하므로 실행기의 연산자 캐시 대신 ctx.cached 를 쓴다
    (ctx.cached 가 OpenAI 실행 키·주소 범위를 키에 붙인다)."""
    base_url, api_key = get_settings().openai_endpoint(ctx.openai_api_key)
    provider = get_provider(p.provider, api_key=api_key, base_url=base_url)
    out = []
    for c in units:
        messages = [{"role": "system", "content": p.prompt},
                    {"role": "user", "content": f"[섹션] {section_path_text(c)}\n\n{c.passage[:p.max_input_chars]}"}]

        def call(messages=messages) -> str:
            return provider.generate(messages, p.model, 0.0, p.max_output_tokens).text.strip()

        parts = ("summary", messages, p.provider, p.model, p.max_output_tokens)
        summary = ctx.cached("summary", parts, call)
        head = section_path_text(c) if p.section_path and c.section_path else ""
        out.append((head + "\n" if head else "") + summary)
    return out
