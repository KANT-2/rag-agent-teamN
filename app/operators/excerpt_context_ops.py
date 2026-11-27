"""Select bounded, contiguous passages from the children that retrieved each parent page."""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from math import log, log2

from pydantic import BaseModel, Field

from app.core.chunking.chunkers import approx_token_count
from app.core.generation.prompts import CONTENT_MARKER, CONTEXT_SEPARATOR, build_messages
from app.operators import operator
from app.operators.answer_ops import CustomPromptParams
from app.operators.retrieval_tokenizers import tokenize_many
from app.pipeline.page_boundaries import split_page_contexts
from app.schemas.models import ContextRecord, ExcludedChunk


class ExcerptParams(BaseModel):
    top_k: int = Field(6, ge=1, le=50, title="최대 근거 수")
    max_chars: int = Field(3200, ge=100, le=100000, title="전체 근거 글자 수")
    page_chars: int = Field(1000, ge=100, le=20000, title="첫 근거의 최대 글자 수")


def _window(text, start, end, width, terms):
    if len(text) <= width:
        return 0, len(text)
    # Prefer an intact child. Long children are centred on a query-bearing line.
    anchor = (start + end) // 2
    if end - start > width:
        lines = list(re.finditer(r"[^\n]+", text[start:end]))
        if lines:
            best = max(lines, key=lambda line: sum(term in line[0].casefold() for term in terms))
            if any(term in best[0].casefold() for term in terms):
                anchor = start + (best.start() + best.end()) // 2
    left = min(max(0, anchor - width // 2), len(text) - width)
    right = left + width
    # Snap to nearby line ends without cutting the retrieved child out.
    if left and (br := text.find("\n", left, min(left + 100, start + 1))) != -1:
        left = br + 1
    if right < len(text) and (br := text.rfind("\n", max(end, right - 100), right)) != -1:
        right = br
    return left, right


def _record(hit, left, right):
    part = hit.text[left:right]
    passage = part.strip()
    if not passage:
        return None
    left += len(part) - len(part.lstrip())
    start = hit.char_start + left if hit.char_start is not None else None
    clipped = passage != hit.text
    cid = f"{hit.chunk_id}#excerpt-{left}-{left+len(passage)}" if clipped else hit.chunk_id
    return ContextRecord(chunk_id=cid, source_file=hit.source_file, pdf_pages=hit.pdf_pages or [hit.pdf_page],
        printed_pages=hit.printed_pages, section_title=hit.section_title, applicable_models=hit.applicable_models,
        text=passage, token_count=approx_token_count(passage), char_start=start,
        char_end=start + len(passage) if start is not None else None, vector_row=hit.vector_row,
        model_scope_basis=hit.model_scope_basis, level=hit.level, expanded_from=hit.expanded_from,
        citation_source_chunk_id=hit.chunk_id if clipped else None)


@operator("context", "ranked_excerpts", "검색된 부분을 중심으로 근거 발췌", ExcerptParams,
          "검색된 자식 청크의 앞뒤 원문을 제한된 글자 수 안에서 여러 물리 페이지에 배분합니다.")
def ranked_excerpts(hits, p: ExcerptParams, ctx):
    records, excluded = [], []
    remaining = p.max_chars
    terms = {s.casefold() for s in re.findall(r"[\w-]{2,}", ctx.query.normalized)}
    for hit in hits:
        if len(records) >= p.top_k or remaining < 80:
            excluded.append(ExcludedChunk(chunk_id=hit.chunk_id, reason="excerpt_budget"))
            continue
        if not hit.text.strip():
            continue
        rank = len(records)
        width = min(remaining, max(80, round(p.page_chars / (1 + .22 * rank))))
        # expanded_from is ordered by original child rank. Use only validated offsets.
        start, end = 0, min(width, len(hit.text))
        for child_id in hit.expanded_from:
            child = ctx.idx.by_id.get(child_id)
            if child is None or hit.char_start is None:
                continue
            offset = child.char_start - hit.char_start
            if offset >= 0 and hit.text[offset:offset + len(child.text)] == child.text:
                start, end = offset, offset + len(child.text)
                break
        left, right = _window(hit.text, start, end, width, terms)
        record = _record(hit, left, right)
        if record:
            records.append(record)
            remaining -= len(record.text)
    return split_page_contexts(records, ctx.idx), excluded


def format_compact_evidence(records):
    blocks, labels = [], {}
    for position, record in enumerate(records, 1):
        label = f"C{position}"
        labels[label] = record.chunk_id
        pages = ",".join(map(str, record.pdf_pages))
        title = f"{record.source_file} {pages}쪽 · {record.section_title}"
        if record.model_scope_basis == "explicit" and record.applicable_models:
            title += " · " + "/".join(record.applicable_models)
        blocks.append(f"[{label}] {title}\n{CONTENT_MARKER}{record.passage}")
    return CONTEXT_SEPARATOR.join(blocks), labels


@operator("prompt", "compact_evidence", "간결한 근거 라벨", CustomPromptParams,
          "출처·절 제목·본문에 명시된 모델 범위를 표시하고 문서 공통 모델 목록의 반복을 줄입니다.")
def compact_evidence(question, records, p: CustomPromptParams, ctx):
    return build_messages(question, records, system=p.system, mode=ctx.mode, target_models=ctx.query.detected_models,
                          user_template=p.user_template, context_formatter=format_compact_evidence)


class PassageParams(BaseModel):
    max_chars: int = Field(4100, ge=150, le=50000, title="전체 근거 글자 수")
    passage_chars: int = Field(870, ge=120, le=6000, title="한 발췌문 최대 글자 수")
    candidate_pages: int = Field(12, ge=1, le=50, title="검토할 검색 결과 수")
    top_k: int = Field(8, ge=1, le=30, title="최대 발췌문 수")


@lru_cache(maxsize=2048)
def _passages(text, title, width):
    """Overlapping spans on paragraph/row boundaries, tokenized once per source."""
    if len(text) <= width:
        spans = [(0, len(text))]
    else:
        cuts = [0]
        for match in re.finditer(r"\n+", text):
            if match.end() - cuts[-1] >= width // 4:
                cuts.append(match.end())
        cuts.append(len(text))
        # Long PDF rows still need retrievable middles and ends.
        points = sorted({n for a, b in zip(cuts, cuts[1:]) for n in range(a, b, max(1, width // 2))} | set(cuts))
        spans = []
        for a in points[:-1]:
            b = points[bisect_right(points, a + width) - 1]
            if b>a and (not spans or b>spans[-1][1]):
                spans.append((a,b))
    values = [text[a:b] for a,b in spans]
    tokens = tokenize_many([title,*values],"kiwi_v3")
    return frozenset(tokens[0]), [(a,b,frozenset(t)) for (a,b),t in zip(spans,tokens[1:])]


@operator("context", "query_passages", "질문과 관련된 문단·표 행 선택", PassageParams,
          "상위 검색 페이지 안에서 질문 어휘, 원래 자식 순위, 이미 선택된 근거를 고려해 원문 구간을 고릅니다.")
def query_passages(hits, p: PassageParams, ctx):
    candidates, frequency = [], Counter()
    query = set(tokenize_many([ctx.query.normalized],"kiwi_v3")[0])
    for rank, hit in enumerate(hits[:p.candidate_pages], 1):
        if not hit.text.strip():
            continue
        title, spans = _passages(hit.text, hit.section_title, min(p.passage_chars, p.max_chars))
        child_spans = []
        if hit.char_start is not None:
            for child_id in hit.expanded_from[:4]:
                child=ctx.idx.by_id.get(child_id)
                if child is not None:
                    child_spans.append((child.char_start-hit.char_start,child.char_end-hit.char_start))
        for a,b,tokens in spans:
            terms=query & tokens
            frequency.update(terms)
            child_score = max((max(0,min(b,y)-max(a,x))/max(1,min(b-a,y-x))/log2(i+2)
                               for i,(x,y) in enumerate(child_spans)),default=0)
            candidates.append((rank,hit,a,b,terms,query & title,child_score))
    weights={s:log(1+(len(candidates)+.5)/(frequency[s]+.5)) for s in query}
    total=sum(weights.values()) or 1
    ranked=[]
    for rank,hit,a,b,terms,title,child_score in candidates:
        lexical=sum(weights[t] for t in terms)/total
        heading=sum(weights[t] for t in title)/total
        score=1.05*lexical + .40*heading + .45/log2(rank+1) + .18*child_score
        ranked.append((score,rank,hit,a,b,terms))
    selected, covered, ranges = [], set(), {}
    remaining=p.max_chars
    while ranked and len(selected)<p.top_k:
        best=None
        for i,(score,rank,hit,a,b,terms) in enumerate(ranked):
            if b-a>remaining:
                continue
            used=ranges.get(hit.chunk_id,[])
            if any(min(end,b)>max(start,a) for start,end in used):
                continue
            novelty=sum(weights[t] for t in terms-covered)/total
            utility=score + .35*novelty - .16*len(used)
            if best is None or utility>best[0]:
                best=(utility,i)
        if best is None:
            break
        _,_,hit,a,b,terms=ranked.pop(best[1])
        record=_record(hit,a,b)
        if record:
            selected.append(record)
            ranges.setdefault(hit.chunk_id,[]).append((a,b))
            covered.update(terms)
            remaining-=len(record.text)
    excluded=[ExcludedChunk(chunk_id=h.chunk_id,reason="passage_selection") for h in hits if h.chunk_id not in ranges]
    return split_page_contexts(selected, ctx.idx), excluded
