"""Operator-owned lexical policies; the core Kiwi tokenizer stays reproducible.

New behavior is selected through a versioned operator parameter. The index loader
only receives a callable and does not know language, aliases, or token policies.
"""
from __future__ import annotations

import re

from app.core.retrieval import tokenizer as legacy

WIFI_RE = re.compile(r"(?<![A-Za-z0-9])(?:wi[\s\u2010-\u2015-]*fi|와이파이)(?![A-Za-z0-9])", re.I)


def _prefix_compounds(morphemes) -> list[str]:
    """Add contiguous prefix+noun compounds alongside the legacy content stems."""
    compounds: list[str] = []
    for i, token in enumerate(morphemes):
        if token.tag != "XPN":
            continue
        if i and morphemes[i - 1].tag == "XPN" and morphemes[i - 1].start + morphemes[i - 1].len == token.start:
            continue
        parts, end, j = [token.form], token.start + token.len, i + 1
        while j < len(morphemes) and morphemes[j].tag == "XPN" and morphemes[j].start == end:
            parts.append(morphemes[j].form)
            end = morphemes[j].start + morphemes[j].len
            j += 1
        if j < len(morphemes) and morphemes[j].tag in {"NNG", "NNP"} and morphemes[j].start == end:
            compounds.append("".join(parts) + morphemes[j].form)
    return compounds


def _v3_protected_tokens(text: str) -> tuple[list[str], str]:
    protected, rest = legacy.protected_tokens(text)
    protected.extend("wifi" for _ in WIFI_RE.finditer(rest))
    return protected, WIFI_RE.sub(" ", rest)


def tokenize_many(texts: list[str], mode: str = "kiwi") -> list[list[str]]:
    if mode != "kiwi_v3":
        return legacy.tokenize_many(texts, mode)
    if not texts:
        return []
    prots, rests = zip(*(_v3_protected_tokens(t) for t in texts))
    return [list(prot) + legacy._content_words(morphemes) + _prefix_compounds(morphemes)
            for prot, morphemes in zip(prots, legacy._kiwi().tokenize(list(rests)))]


def tokenize(text: str, mode: str = "kiwi") -> list[str]:
    return tokenize_many([text], mode)[0]


def tokenizer_override(mode: str):
    """Stable callable identity also separates the index loader's in-memory cache."""
    return tokenize_many if mode == "kiwi_v3" else None
