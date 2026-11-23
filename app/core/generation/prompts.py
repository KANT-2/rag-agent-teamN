"""Prompt Template (버전 관리).

- 새 프롬프트는 기존 버전을 수정하지 말고 새 키(v2, v3 ...)로 추가한다 → 실험 재현성 유지.
- 근거 표기는 [C1], [C2] 같은 짧은 라벨만 쓰게 한다. 라벨 ↔ chunk_id ↔ 파일/페이지 매핑은
  시스템이 관리하고, 최종 답변의 출처 페이지도 시스템이 메타데이터로 붙인다 (LLM 이 페이지를 지어내지 않게).
"""
from __future__ import annotations

import re

from app.schemas.models import ContextRecord

INSUFFICIENT_MARKER = "[근거 부족]"
# 마커 없이도 근거 부족을 밝힌 것으로 보는 표현 (모델이 마커를 빠뜨리는 경우)
ABSTAIN_PHRASES = (INSUFFICIENT_MARKER, "확인할 수 없")

SYSTEM_PROMPTS: dict[str, str] = {
    "v1": (
        "당신은 Brother 프린터·복합기 기술지원 상담원입니다. 반드시 제공된 [근거] 안의 공식 매뉴얼 내용만 사용해 "
        "한국어로 답하십시오.\n"
        "규칙:\n"
        "1. 답변의 각 문장이나 절차 끝에 사용한 근거 라벨을 [C1] 형식으로 표시하십시오. 근거에 없는 라벨을 만들지 마십시오.\n"
        "2. 페이지 번호나 문서명을 직접 쓰지 마십시오. 시스템이 라벨을 이용해 출처를 붙입니다.\n"
        "3. 질문한 모델에 적용되지 않는 근거(적용 모델 목록에 없는 경우)는 사용하지 마십시오.\n"
        f"4. 근거만으로 답할 수 없으면 추측하지 말고 첫 줄에 {INSUFFICIENT_MARKER} 라고 쓰고 확인할 수 없는 이유를 설명하십시오.\n"
        "5. 절차는 번호 목록으로 간결하게 정리하십시오."
    ),
}

LLM_ONLY_SYSTEM = (
    "당신은 Brother 프린터·복합기 기술지원 상담원입니다. 한국어로 답하십시오. "
    f"확실하지 않으면 추측하지 말고 첫 줄에 {INSUFFICIENT_MARKER} 라고 쓰십시오."
)
RAG_USER_TEMPLATE = "[근거]\n{context}\n\n{models}[질문]\n{question}"


# 근거 블록 형식. format_context 가 쓰고 context_blocks 가 같은 형식을 다시 읽는다 (MockProvider 등).
#   [C1] 섹션: …
#   적용 모델: …
#   내용:
#   본문
# 블록 사이는 CONTEXT_SEPARATOR.
CONTEXT_SEPARATOR = "\n\n---\n\n"
CONTENT_MARKER = "내용:\n"
_BLOCK = re.compile(r"^\[(C\d+)\] [^\n]*\n(?:[^\n]*\n)*?" + re.escape(CONTENT_MARKER) + r"(.*?)(?="
                    + re.escape(CONTEXT_SEPARATOR) + r"|\n\n\[|\Z)", re.S | re.M)


def format_context(ctx: list[ContextRecord]) -> tuple[str, dict[str, str]]:
    """반환: (프롬프트에 들어갈 근거 문자열, {라벨: chunk_id})"""
    blocks, labels = [], {}
    for i, c in enumerate(ctx, start=1):
        label = f"C{i}"
        labels[label] = c.chunk_id
        models = ", ".join(c.applicable_models) if c.applicable_models else "불명확"
        blocks.append(f"[{label}] 섹션: {c.section_title}\n적용 모델: {models}\n{CONTENT_MARKER}{c.text}")
    return CONTEXT_SEPARATOR.join(blocks), labels


def context_blocks(text: str) -> list[tuple[str, str]]:
    """format_context 로 만든 근거가 들어 있는 메시지 → [(라벨, 본문)]."""
    return [(m.group(1), m.group(2)) for m in _BLOCK.finditer(text)]


def build_messages(question: str, ctx: list[ContextRecord] | None, *, system: str, mode: str,
                   target_models: list[str] | None = None, user_template: str = RAG_USER_TEMPLATE
                   ) -> tuple[list[dict[str, str]], dict[str, str]]:
    """지시문 + 근거·질문 메시지. user_template 의 {context}·{question}·{models} 를 채운다.
    llm_only 면 근거 없이 LLM_ONLY_SYSTEM 과 질문만."""
    if mode == "llm_only":
        return [{"role": "system", "content": LLM_ONLY_SYSTEM}, {"role": "user", "content": question}], {}
    ctx_text, labels = format_context(ctx or [])
    model_line = f"질문 대상 모델: {', '.join(target_models)}\n" if target_models else ""
    user = user_template.format(context=ctx_text or "(검색된 근거 없음)", models=model_line, question=question)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}], labels
