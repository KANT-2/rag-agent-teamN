"""Versioned document policies. No file names, page numbers or answer-specific rules."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.chunking.stream import build_stream
from app.operators import operator
from app.policies.brother_models import model_scope_markers
from app.schemas.models import Document, DocumentPage, PageRole


class DocumentStreamParams(BaseModel):
    scope_policy: Literal["explicit", "brother_models_v1", "pattern"] = Field(
        "explicit", description="explicit는 입력 블록의 범위만 사용합니다. 도메인별 추론은 명시적으로 선택합니다.")
    scope_pattern: str | None = Field(
        None, description="pattern 정책의 제목 정규식. scope라는 이름의 그룹을 범위 이름으로 사용합니다.")
    exclude_roles: list[PageRole] = Field(
        default_factory=lambda: ["cover", "toc", "navigation"],
        description="입력에 명시된 역할만 제외합니다. 첫쪽이나 목차 부재로 본문을 제외하지 않습니다.")

    @field_validator("scope_pattern")
    @classmethod
    def _pattern(cls, value):
        if value is not None:
            compiled = re.compile(value, re.M)
            if "scope" not in compiled.groupindex:
                raise ValueError("scope_pattern에는 (?P<scope>...) 그룹이 필요합니다.")
        return value

    @model_validator(mode="after")
    def _require_pattern(self):
        if self.scope_policy == "pattern" and not self.scope_pattern:
            raise ValueError("pattern 정책에는 scope_pattern이 필요합니다.")
        return self


def scope_detector(policy: str, pattern: str | None = None):
    if policy == "brother_models_v1":
        return model_scope_markers
    if policy == "pattern":
        if not pattern:
            raise ValueError("pattern 정책에는 scope_pattern이 필요합니다.")
        compiled = re.compile(pattern, re.M)
        return lambda text: [(match.start(), [match.group("scope").strip()])
                             for match in compiled.finditer(text) if match.group("scope").strip()]
    return lambda text: []


@operator("stream", "document_v1", "문서의 명시적 구조 보존", DocumentStreamParams,
          "명시된 페이지 역할·범위에 따라 처리합니다. 첫쪽의 본문과 목차 없는 문서를 보존합니다.")
def document_v1(document: Document, pages: list[DocumentPage], p: DocumentStreamParams):
    # Generic documents never inherit a product family inferred from cover text.
    selected = document if p.scope_policy == "brother_models_v1" else document.model_copy(
        update={"document_models": []})
    excluded = set(p.exclude_roles)
    return build_stream(
        selected, pages, skip_front_matter=False,
        scope_markers=scope_detector(p.scope_policy, p.scope_pattern),
        page_selector=lambda page: page.page_role not in excluded,
    )
