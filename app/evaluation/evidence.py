"""Source-anchored evidence diagnostics, deliberately separate from correctness.

Each required unit must match one alternative inside one retrieved/context
record. Unrelated records cannot donate individual words to fabricate a match.
The original source and page must match as well. Model/row binding still needs
human or separately validated semantic review; anchor coverage is only a
necessary-text diagnostic.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

from app.evaluation.annotations import EvidenceUnit


def normalize_anchor_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.translate(str.maketrans({"‐": "-", "‑": "-", "–": "-", "−": "-"}))
    # Preserve *, #, digits, signs and units: *51 and #51 are different commands.
    return re.sub(r"\s+", "", text.replace("`", "").replace("|", ""))


def _dict(value: Any) -> dict:
    return value.model_dump() if hasattr(value, "model_dump") else value


def score_evidence(records: Iterable[dict], units: Iterable[EvidenceUnit | dict]) -> dict[str, Any]:
    units = [u if isinstance(u, EvidenceUnit) else EvidenceUnit.model_validate(u) for u in units]
    prepared = []
    for value in records:
        r = _dict(value)
        pages = r.get("pdf_pages") or ([r["pdf_page"]] if r.get("pdf_page") else [])
        prepared.append((r, set(pages), normalize_anchor_text(r.get("text", ""))))
    matches = []
    for unit in units:
        found = []
        for r, pages, text in prepared:
            for alternative in unit.alternatives:
                if r.get("source_file") != alternative.source_file or not pages.intersection(alternative.pdf_pages):
                    continue
                if not all(normalize_anchor_text(a) in text for a in alternative.all_of):
                    continue
                if alternative.any_of and not any(normalize_anchor_text(a) in text for a in alternative.any_of):
                    continue
                found.append({"chunk_id": r.get("chunk_id"), "source_file": alternative.source_file,
                              "pdf_pages": sorted(pages.intersection(alternative.pdf_pages))})
                break
        matches.append({"unit_id": unit.unit_id, "matched": bool(found), "records": found})
    n = len(units)
    covered = sum(m["matched"] for m in matches)
    return {"n_evidence_units": n, "n_matched_evidence_units": covered,
            "evidence_unit_recall": covered / n if n else None,
            "evidence_complete": covered == n if n else None, "evidence_matches": matches,
            "evidence_check_kind": "source_page_and_literal_anchors_v1"}
