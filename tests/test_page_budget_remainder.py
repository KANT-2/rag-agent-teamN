from types import SimpleNamespace

from app.operators import get
from app.operators.answer_ops import budget
from app.operators.page_budget_remainder import RemainderParams
from app.schemas.models import SearchResult


def hit(cid,page,text,offset=0,anchors=None):
    return SearchResult(chunk_id=cid, document_id="doc", source_file="doc.pdf", pdf_page=page, pdf_pages=[page],
                        section_title="", text=text, score=1/page, rank=page, retrieval_method="expand_parent",
                        char_start=offset, char_end=offset+len(text), level="page", expanded_from=anchors or [])


def example(cap=10,count=4,minimum=3,bad_anchor=False):
    front=hit("front",1,"one two three four five",200)
    tail=hit("tail",2,"first second third fourth fifth sixth\n\nkey line here",10,["child"])
    child=SimpleNamespace(parent_id="tail",document_id="doc",source_file="doc.pdf",pdf_pages=[2],
                          text="key line here",char_start=10+tail.text.index("key")+int(bad_anchor))
    ctx=SimpleNamespace(idx=SimpleNamespace(by_id={"child":child}))
    p=RemainderParams(top_k=count,max_tokens=cap,min_excerpt_tokens=minimum)
    rows=[front,tail]
    return budget(rows,p,ctx),get("context","page_budget_remainder").fn(rows,p,ctx)


def test_normal_selection_is_preserved_and_remainder_is_an_exact_source_span():
    (before,_),(after,excluded)=example()
    assert after[:len(before)]==before and len(after)==2
    r=after[-1]
    assert r.text=="key line here" and r.citation_source_chunk_id=="tail"
    assert r.char_end-r.char_start==len(r.text)
    assert sum(v.token_count for v in after)<=10
    assert excluded[0].reason=="partial_excerpt:"+r.chunk_id


def test_count_floor_and_unverified_anchor_keep_the_baseline():
    for kwargs in ({"count":1},{"cap":7},{"bad_anchor":True}):
        b,a=example(**kwargs)
        assert a==b
