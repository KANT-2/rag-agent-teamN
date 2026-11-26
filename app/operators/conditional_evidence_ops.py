"""Append bounded evidence for comparison questions without evicting the original passages."""

from collections import Counter
from dataclasses import dataclass
from math import fsum, log1p
from typing import Literal

from pydantic import Field

from app.operators import operator
from app.operators.manual_evidence_ops import (
    ManualEvidenceParams,
    _excerpt,
    _linked_section,
    _source_record,
    _table_after_intro,
    _tokens,
    manual_evidence,
)
from app.pipeline.page_boundaries import split_page_contexts
from app.policies.manual_questions import has_multiple_requirements
from app.schemas.models import ContextRecord


class ConditionalEvidenceParams(ManualEvidenceParams):
    preserve_rows: bool = Field(False, title="기본 발췌에서 표 행 보존")
    follow_reference: bool = Field(False, title="기본 발췌에서 절차 참조 추적")
    extra_passages: int = Field(2, ge=1, le=3, title="복합 질문 추가 발췌 수")
    extra_chars: int = Field(1000, ge=100, le=4000, title="복합 질문 추가 글자 수")
    selection: Literal["complement", "rank"] = Field(
        "rank", title="추가 근거 선택 방식"
    )


@dataclass
class Passage:
    record: ContextRecord
    origin: str
    rank: int
    kind: str
    source: str | None
    matched: frozenset[str]


def _origin(record):
    return record.citation_source_chunk_id or record.chunk_id


def _extra_candidates(hits, base, terms, p, ctx):
    seen = {_origin(record) for record in base}
    # An explicit table or procedure reference takes precedence over the same ranked hit.
    candidates = []
    if p.selection == "complement":
        for rank, record in enumerate(base, 1):
            source = _origin(record)
            original = ctx.idx.by_id.get(source)
            if original is None:
                continue
            table = _table_after_intro(original, ctx.idx)
            if table is not None:
                candidates.append((table, rank, "adjacent_table", source))
            target = _linked_section(record, terms, ctx, seen)
            if target is not None and terms.intersection(_tokens(target.section_title)):
                candidates.append((target, rank, "procedure_reference", source))
    candidates.extend(
        (hit, rank, "retrieved", None) for rank, hit in enumerate(hits[:32], 1)
    )
    passages = []
    target_models = set(ctx.query.model_filter)
    width = p.extra_chars // p.extra_passages
    base_text = {(r.source_file, tuple(r.pdf_pages), r.text.strip()) for r in base}
    for hit, rank, kind, source in candidates:
        if hit.chunk_id in seen or (
            target_models and not target_models.intersection(hit.applicable_models)
        ):
            continue
        seen.add(hit.chunk_id)
        for record in split_page_contexts([_source_record(hit)], ctx.idx):
            if len(record.pdf_pages) != 1:
                continue
            piece = _excerpt(record, terms, width, p.extra_chars, True)
            if (
                piece is None
                or (piece.source_file, tuple(piece.pdf_pages), piece.text.strip())
                in base_text
            ):
                continue
            if piece.text.strip() == piece.section_title.strip():
                continue
            matched = terms.intersection(
                _tokens(piece.passage) | _tokens(piece.section_title)
            )
            passages.append(Passage(piece, hit.chunk_id, rank, kind, source, matched))
    return passages


@operator(
    "context",
    "conditional_evidence",
    "복합 질문에 근거 추가",
    ConditionalEvidenceParams,
    "기본 근거를 유지하고 복합 질문에만 원문 표·절차 또는 부족한 조건을 뒷받침할 발췌를 추가합니다.",
)
def conditional_evidence(hits, p, ctx):
    base, excluded = manual_evidence(hits, p, ctx)
    routed = has_multiple_requirements(ctx.query.normalized, ctx.query.detected_models)
    ctx.note["multiple_requirements"] = routed
    if not routed or not base:
        return base, excluded

    models = set(ctx.query.detected_models)
    terms = _tokens(ctx.query.normalized) - models
    candidates = _extra_candidates(hits, base, terms, p, ctx)
    frequency = Counter(t for candidate in candidates for t in candidate.matched)
    weights = {t: log1p(len(candidates) / n) for t, n in frequency.items()}
    covered = Counter(t for r in base for t in terms.intersection(_tokens(r.passage)))
    model_counts = Counter(
        m for r in base for m in models.intersection(r.applicable_models)
    )
    selected = []
    remaining = p.extra_chars

    def priority(candidate):
        if p.selection == "rank":
            return (-candidate.rank,)
        lexical = fsum(weights[t] / (1 + covered[t]) for t in candidate.matched)
        scope = models.intersection(candidate.record.applicable_models)
        balance = (
            max((1 / (1 + model_counts[m]) for m in scope), default=0)
            if len(models) > 1
            else 0
        )
        return (
            candidate.kind != "retrieved",
            lexical + 4 * balance + 4 / (1 + candidate.rank),
            -candidate.rank,
        )

    for _ in range(p.extra_passages):
        eligible = [c for c in candidates if len(c.record.passage) <= remaining]
        if not eligible:
            break
        chosen = max(eligible, key=priority)
        selected.append(chosen)
        remaining -= len(chosen.record.passage)
        covered.update(chosen.matched)
        model_counts.update(models.intersection(chosen.record.applicable_models))
        candidates = [
            c
            for c in candidates
            if c.origin != chosen.origin
            and not (
                c.record.source_file == chosen.record.source_file
                and c.record.pdf_pages == chosen.record.pdf_pages
                and c.record.text.strip() == chosen.record.text.strip()
            )
        ]

    ctx.note["additional_passages"] = [
        {
            "chunk_id": c.record.chunk_id,
            "from": c.source,
            "source": c.kind,
            "rank": c.rank,
        }
        for c in selected
    ]
    used = {c.origin for c in selected}
    return [*base, *(c.record for c in selected)], [
        r for r in excluded if r.chunk_id not in used
    ]
