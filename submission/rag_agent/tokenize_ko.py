"""BM25 용 한국어 토큰화 (kiwipiepy 형태소 분석 + 모델 코드·영문 그대로 보존)."""

import re
from functools import lru_cache

from kiwipiepy import Kiwi

# 명사, 동사·형용사 어간, 어근, 외국어, 숫자, 한자
_KEEP_TAGS = {"NNG", "NNP", "NR", "VV", "VA", "XR", "SL", "SN", "SH", "MAG"}
# MFC-L2805DW, Wi-Fi, 802.11 같은 덩어리는 쪼개지 않은 형태로도 넣는다
_CODE = re.compile(r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)+|[A-Za-z]+\d+[A-Za-z0-9]*")


@lru_cache(maxsize=1)
def _kiwi() -> Kiwi:
    return Kiwi()


def tokenize(text: str) -> list[str]:
    tokens = [t.form.lower() for t in _kiwi().tokenize(text) if t.tag in _KEEP_TAGS]
    tokens += [m.lower() for m in _CODE.findall(text)]
    return tokens
