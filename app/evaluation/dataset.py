"""Versioned JSONL datasets, including optional source-audit annotations."""
from __future__ import annotations

import hashlib
from pathlib import Path

from app.config import get_settings
from app.evaluation.annotations import AnnotatedEvaluationCase


def eval_dir() -> Path:
    d = get_settings().data_dir / "eval"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_datasets() -> list[str]:
    return sorted(p.stem for p in eval_dir().glob("*.jsonl"))


def load_dataset_path(path: str | Path) -> tuple[list[AnnotatedEvaluationCase], str]:
    """Explicit paths support a read-only evaluator without loading app settings."""
    p = Path(path)
    raw = p.read_bytes()
    cases = [AnnotatedEvaluationCase.model_validate_json(line) for line in raw.decode("utf-8").splitlines()
             if line.strip() and not line.lstrip().startswith("//")]
    ids = [c.question_id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{p.stem}: question_id 중복")
    return cases, "dv_" + hashlib.sha256(raw).hexdigest()[:10]


def load_dataset(name: str) -> tuple[list[AnnotatedEvaluationCase], str]:
    return load_dataset_path(eval_dir() / f"{name}.jsonl")


def verify_source_fingerprints(cases: list[AnnotatedEvaluationCase], pdf_dir: str | Path | None = None) -> dict[str, str]:
    """Fail before a fresh experiment if an audited source changed or is missing."""
    expected: dict[str, str] = {}
    for case in cases:
        for source in getattr(case, "source_documents", []):
            name, digest = source["source_file"], source["sha256"]
            if Path(name).name != name or not name:
                raise ValueError("Audited source must be a filename, not a path")
            if name in expected and expected[name] != digest:
                raise ValueError(f"Conflicting audited source hashes: {name}")
            expected[name] = digest
    if not expected:
        return {}
    directory = Path(pdf_dir) if pdf_dir is not None else get_settings().data_dir / "pdfs"
    actual = {name: hashlib.sha256((directory / name).read_bytes()).hexdigest() for name in expected}
    changed = [name for name in expected if actual[name] != expected[name]]
    if changed:
        raise ValueError("Audited source changed; re-review gold evidence before evaluation: " + ", ".join(changed))
    return actual
