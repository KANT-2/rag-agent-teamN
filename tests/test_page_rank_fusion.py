from types import SimpleNamespace

from app.operators import get
from app.schemas.models import SearchResult


def hit(cid, parent, page, **updates):
    fields = dict(chunk_id=cid, parent_id=parent, document_id="doc", source_file="doc.pdf",
                  pdf_page=page, pdf_pages=[page], section_title="", text=cid, score=1.0,
                  rank=1, retrieval_method="native")
    return SearchResult(**{**fields, **updates})


def run(lists, limit=5, weights=None, parents=None):
    idx = {}
    for hits in lists.values():
        for h in hits:
            if h.parent_id:
                idx[h.parent_id] = hit(h.parent_id,None,h.pdf_page)
    idx.update(parents or {})
    ctx = SimpleNamespace(idx=SimpleNamespace(by_id=idx),weights=weights or {},top_k=limit,note={})
    op = get("fuse","page_rrf")
    return op.fn(lists,op.parse({"k":10}),ctx),ctx.note


def test_two_retrievers_vote_for_same_page_via_different_children():
    a, b = hit("a1","p1",1),hit("a2","p1",1)
    c, d = hit("c","p2",2),hit("d","p3",3)
    rows, trace = run({"bm25":[c,a,b],"dense":[d,b]},limit=2)
    assert len(rows)==2 and rows[0].parent_id=="p1" and rows[0].score==2/12
    assert rows[0].chunk_id=="a1" and rows[0].details["page_ranks"]=={"bm25":2,"dense":2}
    assert trace["candidate_count"]==3 and len(trace["excluded"])==1


def test_repeat_does_not_occupy_page_rank_and_weight_selects_representative():
    a, b, c = hit("a","p",1),hit("b","p",1),hit("c","q",2)
    rows,_=run({"sparse":[a,b,c],"dense":[b]},weights={"sparse":1,"dense":2})
    assert [r.chunk_id for r in rows]==["b","c"]
    assert rows[1].details["page_ranks"]["sparse"]==2
    assert a.rank==1 and not a.details


def test_missing_or_ambiguous_parent_falls_back_to_leaf():
    a,b=hit("a","p",1),hit("b","p",1)
    rows,note=run({"dense":[a,b]},parents={"p":hit("p",None,1,pdf_pages=[1,2])})
    assert [r.chunk_id for r in rows]==["a","b"] and note["candidate_count"]==2
