"""Shared context/message rendering, with compatibility exports for saved policies.

Versioned instructions live in app.policies.prompt_templates. Existing imports,
labels, message formatting, and defaults remain compatible with saved runs.
"""
from __future__ import annotations

import re
from collections.abc import Callable

# Compatibility exports keep historical imports and prompt bytes unchanged.
from app.policies.prompt_templates import (
    ABSTAIN_PHRASES,  # noqa: F401
    INSUFFICIENT_MARKER,  # noqa: F401
    LLM_ONLY_SYSTEM,
    RAG_USER_TEMPLATE,
    SYSTEM_PROMPTS,  # noqa: F401
)
from app.schemas.models import ContextRecord

# 근거 블록 형식. format_context 가 쓰고 context_blocks 가 같은 형식을 다시 읽는다 (MockProvider 등).
#   [C1] 섹션: …
#   적용 모델: …
#   내용:
#   본문
# 블록 사이는 CONTEXT_SEPARATOR.
CONTEXT_SEPARATOR = "\n\n---\n\n"
CONTENT_MARKER = "내용:\n"
_BLOCK = re.compile(r"^\[(C\d+)\] [^\n]*\n(?:[^\n]*\n)*?" + re.escape(CONTENT_MARKER) + r"(.*?)(?="
                    + re.escape(CONTEXT_SEPARATOR) + r"|\n\n\[|\Z)", re.DOTALL | re.MULTILINE)


def format_context(ctx: list[ContextRecord], *, section_label: str = "섹션",
                   scope_label: str = "적용 모델", unknown_scope: str = "불명확",
                   target_models: list[str] | None = None) -> tuple[str, dict[str, str]]:
    """반환: (프롬프트에 들어갈 근거 문자열, {라벨: chunk_id})"""
    blocks, labels = [], {}
    for i, c in enumerate(ctx, start=1):
        label = f"C{i}"
        labels[label] = c.chunk_id
        scope = scope_label
        models = ", ".join(c.applicable_models) if c.applicable_models else unknown_scope
        if target_models:
            matching = [m for m in c.applicable_models if m in target_models]
            if matching and len(matching) < len(c.applicable_models):
                scope, models = "질문 대상 중 적용 모델", ", ".join(matching)
        location = ""
        if c.citation_source_chunk_id is not None:
            pages = ", ".join(map(str, c.pdf_pages))
            printed = ", ".join(c.printed_pages) or "unspecified"
            location = f"Source: {c.source_file} · PDF page {pages} · printed page {printed}\n"
        blocks.append(f"[{label}] {section_label}: {c.section_title}\n{scope}: {models}\n{location}{CONTENT_MARKER}{c.passage}")
    return CONTEXT_SEPARATOR.join(blocks), labels


def context_blocks(text: str) -> list[tuple[str, str]]:
    """format_context 로 만든 근거가 들어 있는 메시지 → [(라벨, 본문)]."""
    return [(m.group(1), m.group(2)) for m in _BLOCK.finditer(text)]


def build_messages(question: str, ctx: list[ContextRecord] | None, *, system: str, mode: str,
                   target_models: list[str] | None = None, user_template: str = RAG_USER_TEMPLATE,
                   llm_only_system: str | None = None, target_label: str = "질문 대상 모델",
                   context_formatter: Callable[[list[ContextRecord]], tuple[str, dict[str, str]]] | None = None
                   ) -> tuple[list[dict[str, str]], dict[str, str]]:
    """지시문 + 근거·질문 메시지. user_template 의 {context}·{question}·{models} 를 채운다.
    llm_only 면 근거 없이 LLM_ONLY_SYSTEM 과 질문만."""
    if mode == "llm_only":
        return [{"role": "system", "content": LLM_ONLY_SYSTEM if llm_only_system is None else llm_only_system}, {"role": "user", "content": question}], {}
    ctx_text, labels = (context_formatter or format_context)(ctx or [])
    model_line = f"{target_label}: {', '.join(target_models)}\n" if target_models else ""
    user = user_template.format(context=ctx_text or "(검색된 근거 없음)", models=model_line, question=question)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}], labels
