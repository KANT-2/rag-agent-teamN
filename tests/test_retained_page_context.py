from types import SimpleNamespace

import pytest

from app.core.chunking.chunkers import approx_token_count
from app.operators import get
from app.operators.answer_ops import BudgetParams, budget
from app.pipeline.online import to_result
from app.schemas.models import Chunk


def span(cid, text, start=0, parent_id=None, page=1, **fields):
    return Chunk(chunk_id=cid, document_id='manual', source_file='manual.pdf', pdf_pages=[page],
                 printed_pages=[str(page)], section_title='Paper', text=text, char_start=start,
                 char_end=start+len(text), token_count=approx_token_count(text), chunk_index=0,
                 method='manual', level='chunk' if parent_id else 'page', parent_id=parent_id, **fields)


def evaluate(parent_changes=None, max_tokens=1000, order='relevance'):
    text = 'Load plain paper. Keep the tray closed. Press start.'
    p = span('p', text).model_copy(update=parent_changes or {})
    a = span('a', 'Load plain paper.', parent_id='p')
    b = span('b', 'Press start.', text.index('Press'), parent_id='p')
    c = span('c', 'Separate instruction.', start=len(text) + 1, page=2)
    idx = SimpleNamespace(by_id={x.chunk_id:x for x in [p,a,b,c]})
    params = BudgetParams(top_k=3, max_tokens=max_tokens, order=order)
    hits = [to_result(x, 1/i, i, 'bm25') for i,x in enumerate([c,a,b],1)]
    ctx = SimpleNamespace(idx=idx)
    return budget(hits, params, ctx), get('context','retained_pages').fn(hits, params, ctx)


def test_source_aligned_page_replaces_both_children_and_keeps_unrelated_hit():
    (original,_),(upgraded,excluded)=evaluate()
    assert [r.chunk_id for r in upgraded]==['c','p']
    assert upgraded[1].expanded_from==['a','b']
    assert all(r.passage in upgraded[1].passage for r in original[1:])
    assert {e.chunk_id:e.reason for e in excluded}=={'a':'retained_in_page:p','b':'retained_in_page:p'}
    assert [r.chunk_id for r in evaluate(order='document')[1][0]]==['p','c']


@pytest.mark.parametrize('changes', [
    {'text':'Other text covering the same apparent page.'}, {'pdf_pages':[1,2]},
    {'applicable_models':['DCP-T830DW']}, {'conditions':['special paper']},
    {'source_file':'other.pdf'}, {'char_start':1},
])
def test_inexact_source_or_scope_keeps_selected_chunks(changes):
    baseline, candidate=evaluate(changes)
    assert candidate==baseline


def test_exact_budget_boundary_uses_rendered_passage_counts():
    _,(upgraded,_)=evaluate()
    tokens=sum(r.token_count for r in upgraded)
    (_, _),(at_limit,_)=evaluate(max_tokens=tokens)
    assert [r.chunk_id for r in at_limit]==['c','p']
    baseline,candidate=evaluate(max_tokens=tokens-1)
    assert candidate==baseline
