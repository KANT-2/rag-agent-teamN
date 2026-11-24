"""Optional audit annotations; ordinary EvaluationCase JSONL remains valid.

Evidence anchors test whether necessary source text survived retrieval/context
assembly. They are not an entailment judge or an automatic answer grader.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.models import EvaluationCase

CorpusAnswerability = Literal["full", "partial", "absent", "false_premise"]
ResponseJudgement = Literal["answered", "partial", "abstained"]


class EvidenceAlternative(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_file: str
    pdf_pages: list[int] = Field(min_length=1)
    all_of: list[str] = Field(min_length=1)
    any_of: list[str] = []

    @model_validator(mode="after")
    def check_source_and_anchors(self):
        if not self.source_file or any(p < 1 for p in self.pdf_pages):
            raise ValueError("Evidence needs a source file and 1-based PDF pages")
        if any(not s.strip() for s in [*self.all_of, *self.any_of]):
            raise ValueError("Evidence anchors cannot be empty")
        return self


class EvidenceUnit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit_id: str
    description: str
    alternatives: list[EvidenceAlternative] = Field(min_length=1)
    required_models: list[str] = []  # Human review scope, not inferred from model-name co-occurrence.


class AnnotatedEvaluationCase(EvaluationCase):
    corpus_answerability: CorpusAnswerability | None = None
    gold_evidence_units: list[EvidenceUnit] = []
    gold_sources: list[dict] = []
    answer_rubric: list[str] = []
    annotation_notes: list[str] = []
    cohort: str | None = None
    historical_observation: dict = {}
    source_documents: list[dict] = []

    @model_validator(mode="after")
    def check_annotation_consistency(self):
        ids = [u.unit_id for u in self.gold_evidence_units]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate gold evidence unit_id")
        if self.corpus_answerability == "absent" and self.gold_evidence_units:
            raise ValueError("Absent answers must not have positive evidence units")
        return self


def answerability(case: EvaluationCase | dict) -> str:
    """Prefer the audited category; old boolean datasets retain their meaning."""
    get = case.get if isinstance(case, dict) else lambda k, d=None: getattr(case, k, d)
    return get("corpus_answerability") or ("absent" if get("answerable", True) is False else "full")
