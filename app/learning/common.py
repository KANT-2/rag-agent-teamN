from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from app.config import get_settings, estimate_llm_cost
from app.evaluation.dataset import list_datasets, load_dataset

MAX_TEXT = 12000
MAX_ROWS = 2000


def words(text: str) -> list[str]:
    return re.findall(r'[가-힣A-Za-z0-9]+(?:[-][A-Za-z0-9]+)*', text.lower())


def sample_question(files: list[str]) -> str:
    for name in list_datasets():
        try:
            cases, _ = load_dataset(name)
            for case in cases:
                if not files or case.gold_source_file in files:
                    return case.question
        except (ValueError, OSError):
            continue
    return '이 문서에서 문제를 해결하는 방법은 무엇인가요?'


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def cache_file(category: str, identity) -> Path:
    return get_settings().artifact_dir / 'learning' / category / f'{digest(identity)}.json'


def read_cached(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def write_cached(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix='.pending-')
    try:
        with os.fdopen(handle, 'w') as stream:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def estimate(step: dict, texts: list[str], output: int = 0) -> dict:
    op, params = step.get('op'), step.get('params', {})
    # UTF-8 bytes are a conservative token upper bound, not an exact tokenizer.
    tokens = sum(len(text.encode()) for text in texts)
    model = params.get('model', '')
    cost = 0.0 if op != 'openai' else estimate_llm_cost(model, tokens, output)
    # Official model pages, checked 2026-11-25. Team pricing overrides this snapshot.
    if cost is None and not output:
        price = {'text-embedding-3-small': .02, 'text-embedding-3-large': .13, 'text-embedding-ada-002': .1}.get(model)
        cost = None if price is None else tokens * price / 1_000_000
    return {'usd': cost, 'input_tokens_upper_bound': tokens, 'seconds': [1, 30] if op == 'openai' else [1, 20],
            'model': model or op, 'pricing_date': '2026-11-25',
            'pricing_source': 'https://developers.openai.com/api/docs/models/' + model if model.startswith('text-embedding-') else None}
