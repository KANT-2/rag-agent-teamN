"""청킹 기본 연산 (직접 구현). 청킹 연산자(app/operators/chunk_ops.py)가 이 함수들을 조합한다.

모든 함수는 (start, end) 문자 오프셋 구간을 다루고, spans_to_units() 가 오프셋으로
페이지/섹션/적용 모델 메타데이터를 붙여 Chunk 로 만든다.

- fixed_spans / token_fixed_spans : size 마다 자른다 (stride = size - overlap). 문장 중간에서 잘릴 수 있다.
- recursive_unit_spans            : 큰 구분자("\\n\\n")부터 작은 구분자(" ", "") 순으로 size 이하 조각으로 나눈 뒤,
                                    인접 조각을 size 까지 다시 합친다. 겹침은 이전 청크 끝의 조각들로 채운다.

토큰 수: approx_token_count() 는 '단어/기호 단위' 근사치이다 (실제 LLM 토크나이저와 다름).
"""
from __future__ import annotations

import re
from typing import Callable

from app.core.chunking.stream import DocStream, segments_for_span
from app.core.parsing.models_detect import model_scope_header
from app.schemas.models import MODEL_SCOPE_BASES, Chunk, TableReference

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[가-힣]+|[^\sA-Za-z0-9가-힣]")


def approx_token_count(text: str) -> int:
    return len(_TOKEN_RE.findall(text))


Length = Callable[[int, int], int]


def length_fn(text: str, unit: str = "chars") -> Length:
    """구간 길이 재는 방법: chars = 문자 수, tokens = approx_token_count (단어/기호 근사)."""
    if unit == "tokens":
        return lambda s, e: len(_TOKEN_RE.findall(text, s, e))
    return lambda s, e: e - s


def token_fixed_spans(text: str, start: int, end: int, size: int, overlap: int) -> list[tuple[int, int]]:
    """토큰 size 개씩 자른다 (stride = size - overlap). 경계는 토큰 시작 위치."""
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("0 <= overlap < size 이어야 합니다")
    toks = [m.start() for m in _TOKEN_RE.finditer(text, start, end)]
    if len(toks) <= size:
        return [(start, end)]
    spans, i = [], 0
    while i < len(toks):
        j = i + size
        spans.append((start if i == 0 else toks[i], toks[j] if j < len(toks) else end))
        if j >= len(toks):
            break
        i += size - overlap
    return spans


def unit_fixed_spans(text: str, start: int, end: int, size: int, overlap: int, unit: str) -> list[tuple[int, int]]:
    return token_fixed_spans(text, start, end, size, overlap) if unit == "tokens" else fixed_spans(start, end, size, overlap)


def fixed_spans(start: int, end: int, size: int, overlap: int) -> list[tuple[int, int]]:
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("0 <= overlap < size 이어야 합니다")
    stride = size - overlap
    spans = []
    s = start
    while s < end:
        e = min(s + size, end)
        spans.append((s, e))
        if e == end:
            break
        s += stride
    return spans


def _cuts(text: str, start: int, end: int, sep: str, regex: bool) -> list[int]:
    """구분자 뒤(구분자는 앞 조각에 포함) 자를 위치들. 정규식이 폭 0 이면 일치 위치 앞에서 자른다."""
    if not regex:
        sub = text[start:end]
        out, idx = [], sub.find(sep)
        while idx != -1:
            out.append(start + idx + len(sep))
            idx = sub.find(sep, idx + len(sep))
        return out
    return [m.end() if m.end() > m.start() else m.start()
            for m in re.compile(sep, re.M).finditer(text, start, end)]


def _split_pieces(text: str, start: int, end: int, seps: list[str], size: int, length: Length | None = None,
                  regex: bool = False, unit: str = "chars") -> list[tuple[int, int]]:
    """[start,end) 를 size 이하 조각들로 분할. 조각은 연속적이며 원문을 빠짐없이 덮는다."""
    length = length or (lambda s, e: e - s)
    if length(start, end) <= size:
        return [(start, end)]
    for i, sep in enumerate(seps):
        if sep == "":
            return unit_fixed_spans(text, start, end, size, 0, unit)
        cuts = [c for c in dict.fromkeys(_cuts(text, start, end, sep, regex)) if start < c < end]
        if not cuts:
            continue
        pieces: list[tuple[int, int]] = []
        cur = start
        for cut in cuts:
            pieces.append((cur, cut))
            cur = cut
        if cur < end:
            pieces.append((cur, end))
        out: list[tuple[int, int]] = []
        for ps, pe in pieces:
            out.extend(_split_pieces(text, ps, pe, seps[i + 1:], size, length, regex, unit)
                       if length(ps, pe) > size else [(ps, pe)])
        return out
    return unit_fixed_spans(text, start, end, size, 0, unit)


def _merge_pieces(pieces: list[tuple[int, int]], size: int, overlap: int,
                  length: Length | None = None) -> list[tuple[int, int]]:
    length = length or (lambda s, e: e - s)
    spans: list[tuple[int, int]] = []
    i = 0
    n = len(pieces)
    while i < n:
        j = i
        while j + 1 < n and length(pieces[i][0], pieces[j + 1][1]) <= size:
            j += 1
        spans.append((pieces[i][0], pieces[j][1]))
        if j + 1 >= n:
            break
        # 다음 청크 시작: 현재 청크의 마지막 조각들 중 overlap 이하만큼 되돌아간다
        k = j + 1
        while overlap > 0 and k - 1 > i and length(pieces[k - 1][0], pieces[j][1]) <= overlap \
                and length(pieces[k - 1][0], pieces[j + 1][1]) <= size:
            k -= 1
        i = k
    return spans


def recursive_unit_spans(text: str, start: int, end: int, size: int, overlap: int, separators: list[str],
                         unit: str = "chars", regex: bool = False) -> list[tuple[int, int]]:
    length = length_fn(text, unit)
    pieces = _split_pieces(text, start, end, list(separators), size, length, regex, unit)
    return _merge_pieces(pieces, size, overlap, length)


def spans_to_units(stream: DocStream, spans: list[tuple[int, int, str | None]], tag: str, method: str,
                   level: str = "chunk", *,
                   tables: dict[tuple[int, int, str | None], TableReference] | None = None) -> list[Chunk]:
    """구간 → 청크(단위). 페이지·섹션·적용 모델은 스트림 세그먼트에서 오프셋으로 역추적한다."""
    chunks: list[Chunk] = []
    doc = stream.document
    for s, e, parent_id in spans:
        body = stream.text[s:e]
        table = tables.get((s, e, parent_id)) if tables else None
        if not table and not has_chunk_content(body):
            continue  # 모델 헤더/그림 번호만 있는 조각 (그림 위의 라벨) 은 검색 가치가 없다
        segs = segments_for_span(stream, s, e)
        pages = sorted({g.pdf_page for g in segs})
        printed = list(dict.fromkeys(g.printed_page for g in sorted(segs, key=lambda g: g.start)))
        section_path = segs[0].section_path if segs else []
        explicit = [g for g in segs if g.basis == "explicit"]
        if explicit and len(explicit) == len(segs):
            models = list(dict.fromkeys(m for g in explicit for m in g.models))
            basis = "explicit"
        elif explicit:
            # 일반 설명 + 모델별 절차가 섞인 청크: 문서 기본 모델 전체 (일부 절차는 특정 모델 한정)
            models = list(doc.document_models)
            basis = "document_default"
        else:
            models = list(segs[0].models) if segs else []
            basis = segs[0].basis if segs else "unknown"
        chunks.append(Chunk(
            chunk_id=f"{doc.document_id}-{tag}-{len(chunks):05d}",
            document_id=doc.document_id, source_file=doc.source_file,
            pdf_pages=pages, printed_pages=printed,
            section_title=section_path[-1] if section_path else "", section_path=section_path,
            text=body.strip(), char_start=s, char_end=e, table=table,
            token_count=approx_token_count(table.passage(body) if table else body),
            chunk_index=len(chunks), method=method, applicable_models=models, model_scope_basis=basis,
            level=level, parent_id=parent_id,
            content_types=list(dict.fromkeys(g.kind for g in segs)),
            conditions=list(dict.fromkeys(condition for g in segs for condition in g.conditions)),
        ))
    return chunks


def has_chunk_content(body: str) -> bool:
    rest = [ln for ln in body.split("\n")
            if ln.strip() and model_scope_header(ln) is None and not ln.strip().isdigit() and ln.strip() != "•"]
    return len("".join(rest).strip()) >= 5


def chunk_stats(chunks: list[Chunk]) -> dict:
    if not chunks:
        return {"count": 0}
    lens = [len(c.text) for c in chunks]
    toks = [c.token_count for c in chunks]
    return {
        "count": len(chunks), "chars_avg": round(sum(lens) / len(lens), 1), "chars_min": min(lens),
        "chars_max": max(lens), "tokens_avg": round(sum(toks) / len(toks), 1),
        "model_scope": {b: sum(1 for c in chunks if c.model_scope_basis == b)
                        for b in MODEL_SCOPE_BASES},
    }
