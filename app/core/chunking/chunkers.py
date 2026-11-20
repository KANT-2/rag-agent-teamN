"""Chunking 알고리즘 (직접 구현).

모든 청커는 (start, end) 문자 오프셋 구간 목록을 반환하고, 공통 함수 spans_to_chunks() 가
오프셋을 이용해 페이지/섹션/적용 모델 메타데이터를 붙인다.

1) fixed     : chunk_size 문자마다 자른다. stride = chunk_size - overlap.
               단순하지만 문장/절차 단계 중간에서 잘릴 수 있다.
2) recursive : 큰 구분자("\\n\\n") 부터 작은 구분자(" ", "") 순으로 시도하며 chunk_size 이하 조각으로 나눈 뒤,
               인접 조각을 chunk_size 까지 다시 합친다. 겹침은 이전 청크 끝의 조각들로 채운다.
3) section   : 매뉴얼 섹션(TOC 항목) 경계를 절대 넘지 않는다. 섹션이 chunk_size 보다 크면
               섹션 내부에서 recursive 분할을 적용한다. 모델 블록 경계에서도 먼저 나눈다.
4) page      : PDF 한 쪽을 한 청크로 삼는다(비교 기준선). 쪽이 chunk_size 보다 크면 그 쪽 안에서 recursive 분할.

토큰 수: approx_token_count() 는 '단어/기호 단위' 근사치이다 (실제 LLM 토크나이저와 다름).
"""
from __future__ import annotations

import re
from typing import Callable

from app.config import ChunkConfig
from app.core.chunking.stream import DocStream, segments_for_span
from app.core.parsing.models_detect import is_model_only_line
from app.schemas.models import Chunk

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


# ---------------------------------------------------------------------------
# 1) Fixed-size
# ---------------------------------------------------------------------------
def fixed_spans(start: int, end: int, size: int, overlap: int) -> list[tuple[int, int]]:
    if size <= 0:
        raise ValueError("chunk_size must be > 0")
    if not 0 <= overlap < size:
        raise ValueError("0 <= overlap < chunk_size 이어야 합니다")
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


# ---------------------------------------------------------------------------
# 2) Recursive
# ---------------------------------------------------------------------------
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


def recursive_spans(text: str, start: int, end: int, cfg: ChunkConfig) -> list[tuple[int, int]]:
    pieces = _split_pieces(text, start, end, list(cfg.separators), cfg.chunk_size)
    return _merge_pieces(pieces, cfg.chunk_size, cfg.chunk_overlap)


def recursive_unit_spans(text: str, start: int, end: int, size: int, overlap: int, separators: list[str],
                         unit: str = "chars", regex: bool = False) -> list[tuple[int, int]]:
    length = length_fn(text, unit)
    pieces = _split_pieces(text, start, end, list(separators), size, length, regex, unit)
    return _merge_pieces(pieces, size, overlap, length)


# ---------------------------------------------------------------------------
# 3) Section-based
# ---------------------------------------------------------------------------
def section_spans(stream: DocStream, cfg: ChunkConfig) -> list[tuple[int, int]]:
    bounds = sorted(set(stream.section_starts + [len(stream.text)]))
    spans: list[tuple[int, int]] = []
    for s, e in zip(bounds, bounds[1:]):
        # 섹션 내부의 모델 블록 경계(명시적 모델 범위가 바뀌는 지점)에서 먼저 나눈다
        cuts = [s]
        prev = None
        for seg in stream.segments:
            if s <= seg.start < e:
                key = (tuple(seg.models), seg.basis)
                if prev is not None and key != prev and seg.start > cuts[-1]:
                    cuts.append(seg.start)
                prev = key
        cuts.append(e)
        for bs, be in zip(cuts, cuts[1:]):
            spans.extend(recursive_spans(stream.text, bs, be, cfg))
    return spans


# ---------------------------------------------------------------------------
# 4) Page-based
# ---------------------------------------------------------------------------
def page_spans(stream: DocStream, cfg: ChunkConfig) -> list[tuple[int, int]]:
    starts = sorted(stream.page_starts.values())
    bounds = starts + [len(stream.text)]
    spans: list[tuple[int, int]] = []
    for s, e in zip(bounds, bounds[1:]):
        if e <= s:
            continue
        spans.extend([(s, e)] if e - s <= cfg.chunk_size else recursive_spans(stream.text, s, e, cfg))
    return spans


# ---------------------------------------------------------------------------
# 공통: 오프셋 → Chunk
# ---------------------------------------------------------------------------
def chunk_stream(stream: DocStream, cfg: ChunkConfig) -> list[Chunk]:
    """v1 ChunkConfig 로 자르기 (예전 호출부 호환). 실제 파이프라인은 levels.build_levels 를 쓴다."""
    return legacy_chunk_stream(stream, cfg)


def legacy_chunk_stream(stream: DocStream, cfg: ChunkConfig) -> list[Chunk]:
    text = stream.text
    if cfg.method == "fixed":
        spans = fixed_spans(0, len(text), cfg.chunk_size, cfg.chunk_overlap)
    elif cfg.method == "recursive":
        spans = recursive_spans(text, 0, len(text), cfg)
    elif cfg.method == "section":
        spans = section_spans(stream, cfg)
    elif cfg.method == "page":
        spans = page_spans(stream, cfg)
    else:
        raise ValueError(f"unknown chunking method: {cfg.method}")
    return spans_to_chunks(stream, spans, cfg)


def legacy_tag(cfg: ChunkConfig) -> str:
    return f"{cfg.method[:3]}{cfg.chunk_size}o{cfg.chunk_overlap}"  # page → "pag"


def spans_to_chunks(stream: DocStream, spans: list[tuple[int, int]], cfg: ChunkConfig) -> list[Chunk]:
    return spans_to_units(stream, [(s, e, None) for s, e in spans], legacy_tag(cfg), cfg.method)


def spans_to_units(stream: DocStream, spans: list[tuple[int, int, str | None]], tag: str, method: str,
                   level: str = "chunk") -> list[Chunk]:
    """구간 → 청크(단위). 페이지·섹션·적용 모델은 스트림 세그먼트에서 오프셋으로 역추적한다."""
    chunks: list[Chunk] = []
    doc = stream.document
    for s, e, parent_id in spans:
        body = stream.text[s:e]
        if not _has_content(body):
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
            text=body.strip(), char_start=s, char_end=e, token_count=approx_token_count(body),
            chunk_index=len(chunks), method=method, applicable_models=models, model_scope_basis=basis,
            level=level, parent_id=parent_id,
        ))
    return chunks


def _has_content(body: str) -> bool:
    rest = [ln for ln in body.split("\n")
            if ln.strip() and not is_model_only_line(ln) and not ln.strip().isdigit() and ln.strip() != "•"]
    return len("".join(rest).strip()) >= 5


def search_text(chunk: Chunk, cfg: ChunkConfig) -> str:
    """임베딩/BM25 에 들어가는 텍스트. 섹션 경로를 앞에 붙이면 '어떤 주제의 내용인지' 정보가 추가된다."""
    if cfg.prepend_section_title and chunk.section_path:
        return " > ".join(chunk.section_path) + "\n" + chunk.text
    return chunk.text


def chunk_stats(chunks: list[Chunk]) -> dict:
    if not chunks:
        return {"count": 0}
    lens = [len(c.text) for c in chunks]
    toks = [c.token_count for c in chunks]
    return {
        "count": len(chunks), "chars_avg": round(sum(lens) / len(lens), 1), "chars_min": min(lens),
        "chars_max": max(lens), "tokens_avg": round(sum(toks) / len(toks), 1),
        "model_scope": {b: sum(1 for c in chunks if c.model_scope_basis == b)
                        for b in ("explicit", "document_default", "unknown")},
    }
