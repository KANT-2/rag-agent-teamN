"""Pack whole instructions and table rows from the ranked physical pages."""
from __future__ import annotations

import re
from bisect import bisect_right

from app.operators import operator
from app.operators.excerpt_context_ops import ExcerptParams, _record, _window
from app.operators.retrieval_tokenizers import tokenize_many
from app.pipeline.page_boundaries import split_page_contexts
from app.schemas.models import ExcludedChunk


_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n+")
_NATIVE = re.compile(r"(?m)^## 같은 페이지의 PDF 원문[ \t]*$")
_RELATED = re.compile(r"(?m)^(?:#{1,3} )?관련 (?:내용|정보|항목)[ :：]*$")
_STEP = re.compile(r"(?m)^[ \t]*[0-9]{1,2}[.)][ \t]+\S")
_TABLE = re.compile(r"(?m)^[ \t]*\|[^\n]+\|")


def _source_region(hit, idx):
    start, end = 0, 0
    for identifier in hit.expanded_from:
        child = idx.by_id.get(identifier)
        if child is None or hit.char_start is None or child.char_start is None:
            continue
        start = child.char_start - hit.char_start
        if start >= 0 and hit.text[start:start+len(child.text)] == child.text:
            end = start + len(child.text)
            break
        start = 0
    left, right = 0, len(hit.text)
    native = _NATIVE.search(hit.text)
    if native:
        if start >= native.end():
            left = native.end()
        elif end <= native.start():
            right = native.start()
    menu = _RELATED.search(hit.text, left, right)
    if menu and menu.start() > left and start < menu.start():
        right = menu.start()
    return left, right, max(0, start-left), min(end, right)-left


def _paragraph_window(text, child_start, child_end, width, terms):
    if len(text) <= width:
        return 0, len(text)
    starts, ends = [0], []
    for match in _PARAGRAPH_BREAK.finditer(text):
        ends.append(match.start())
        starts.append(match.end())
    ends.append(len(text))

    def score(a, b):
        size = max(1, min(width, child_end-child_start))
        overlap = max(0, min(b,child_end)-max(a,child_start)) / size
        content = text[a:b].casefold()
        lexical = sum(term in content for term in terms) / max(1, len(terms))
        return 1.2 * overlap + lexical + .16 * (b-a)/width

    best = None
    for i, a in enumerate(starts):
        j = bisect_right(ends, a+width)-1
        if j >= i:
            b = ends[j]
            value = score(a,b)
            if best is None or value > best[0]:
                best = value, a, b
    # A single long table/procedure paragraph may exceed the entire allowance.
    left, right = _window(text, child_start, child_end, width, terms)
    if best is None or score(left,right) > best[0] + .18:
        return left, right
    return best[1], best[2]


@operator("context", "section_blocks", "절차와 표의 원문 단위 보존", ExcerptParams,
          "상위 페이지의 번호 절차와 표에 공간을 더 배분하고 가능한 한 문단과 표 행의 경계에서 자릅니다.")
def section_blocks(hits, p: ExcerptParams, ctx):
    records, excluded = [], []
    remaining = p.max_chars
    terms = set(tokenize_many([ctx.query.normalized], "kiwi_v3")[0])
    for hit in hits:
        if len(records) >= p.top_k or remaining < 80:
            excluded.append(ExcludedChunk(chunk_id=hit.chunk_id, reason="excerpt_budget"))
            continue
        left, right, child_start, child_end = _source_region(hit, ctx.idx)
        body = hit.text[left:right]
        if not body.strip():
            continue
        structured = _TABLE.search(body) or len(_STEP.findall(body)) >= 2
        rank = len(records)
        allowance = p.page_chars / (1 + .26 * rank)
        width = min(remaining, max(80, round(allowance * (1.45 if structured and rank < 3 else .90))))
        a, b = _paragraph_window(body, child_start, child_end, width, terms)
        record = _record(hit, left+a, left+b)
        if record:
            records.append(record)
            remaining -= len(record.text)
    return split_page_contexts(records, ctx.idx), excluded
