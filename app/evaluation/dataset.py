"""평가 데이터셋 (JSONL).

data/eval/<name>.jsonl — 한 줄에 EvaluationCase 1개.
- origin: official_dev (대회 공개 10문항) / team_made (팀 제작, 공식 PDF 로 검증) / smoke (동작 확인용)
- dataset_version = 파일 내용 해시 → 문항을 고치면 버전이 바뀐다.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from app.config import get_settings
from app.schemas.models import EvaluationCase


def eval_dir() -> Path:
    d = get_settings().data_dir / "eval"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_datasets() -> list[str]:
    return sorted(p.stem for p in eval_dir().glob("*.jsonl"))


def load_dataset(name: str) -> tuple[list[EvaluationCase], str]:
    p = eval_dir() / f"{name}.jsonl"
    raw = p.read_bytes()
    cases = [EvaluationCase.model_validate_json(line) for line in raw.decode("utf-8").splitlines()
             if line.strip() and not line.lstrip().startswith("//")]
    ids = [c.question_id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{name}: question_id 중복")
    return cases, "dv_" + hashlib.sha256(raw).hexdigest()[:10]
