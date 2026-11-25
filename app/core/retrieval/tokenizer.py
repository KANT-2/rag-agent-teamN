"""BM25용 한국어 토크나이저.

1) 보호 토큰 추출: 모델명(MFC-L2800DW), 오류 코드(TS-05, B1 같은 형태)는 형태소 분석기가
   쪼개 버리지 않도록 먼저 정규식으로 뽑아 하나의 토큰으로 유지한다.
2) 나머지 텍스트는 Kiwi 형태소 분석 → 내용어 품사만 남긴다 (조사/어미 제거).
   예) "용지가 걸렸습니다" → ["용지", "걸리"]

mode
- kiwi        : 위 방식 (기본)
- whitespace  : 공백 분리 (형태소 분석 효과를 비교하기 위한 베이스라인)
- char_bigram : 공백 제거 후 2글자씩 (형태소 분석기 없이 한국어를 다루는 대안)
"""
from __future__ import annotations

import re
from functools import lru_cache

from app.core.parsing.models_detect import QUERY_MODEL_RE, canonical_model

# Unicode \b treats Korean particles as word characters; code boundaries are ASCII.
# A longer ASCII identifier must not accidentally match a valid-looking substring.
ERROR_CODE_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,3}-\d{2,3}(?![A-Za-z0-9])", re.I)
TOKENIZER_VERSION = 2
CONTENT_TAGS = {"NNG", "NNP", "NNB", "NR", "VV", "VA", "XR", "SL", "SN", "SH", "MAG"}


@lru_cache(maxsize=1)
def _kiwi():
    from kiwipiepy import Kiwi

    return Kiwi()


def protected_tokens(text: str) -> tuple[list[str], str]:
    toks: list[str] = []
    for series, body in QUERY_MODEL_RE.findall(text):
        toks.append(canonical_model(series, body))
    text = QUERY_MODEL_RE.sub(" ", text)
    for code in ERROR_CODE_RE.findall(text):
        toks.append(code.upper())
    text = ERROR_CODE_RE.sub(" ", text)
    return toks, text


def tokenize(text: str, mode: str = "kiwi") -> list[str]:
    return tokenize_many([text], mode)[0]


def _content_words(morphemes) -> list[str]:
    """내용어만. 용언(VV/VA)은 어간 그대로 (걸리, 끼이 …), 영문은 소문자로."""
    return [m.form.lower() if m.tag == "SL" else m.form for m in morphemes if m.tag in CONTENT_TAGS]


def tokenize_many(texts: list[str], mode: str = "kiwi") -> list[list[str]]:
    if mode == "whitespace":
        return [[t.lower() for t in re.findall(r"\S+", text)] for text in texts]
    if mode == "char_bigram":
        squeezed = [re.sub(r"\s+", "", text.lower()) for text in texts]
        return [[s[i:i + 2] for i in range(len(s) - 1)] for s in squeezed]
    if not texts:
        return []
    prots, rests = zip(*(protected_tokens(t) for t in texts))
    # Kiwi 는 여러 문장을 한 번에 처리하는 편이 빠르다
    return [list(prot) + _content_words(morphemes) for prot, morphemes in zip(prots, _kiwi().tokenize(list(rests)))]
