from types import SimpleNamespace

import numpy as np
import pytest

from app.core.chunking.chunkers import approx_token_count
from app.operators import get
from app.operators.structured_page_budget import StructuredPageParams, structured_page_budget
from app.pipeline.index_store import IndexInfo, LoadedIndex
from app.config import Step
from app.schemas.models import SearchResult


def passage(cid, page, text):
    return SearchResult(chunk_id=cid, document_id="doc", source_file="manual.pdf", section_title="설정",
                        pdf_page=page, pdf_pages=[page], text=text, score=1, rank=page, retrieval_method="test",
                        level="page", char_start=100, char_end=100+len(text), expanded_from=[cid+"-leaf"])


def test_packing_priority_restore_offsets_and_appendix_hit():
    body = "Press Start and close the cover after loading the specified paper in the tray. " * 2
    appendix = "Load paper then press Start in the step shown." * 2
    page = passage("one", 1, body + "\n## 같은 페이지의 PDF 원문\n" + appendix)
    other = passage("two", 2, "Continue with the next calibration step. " * 4)
    leaf = SimpleNamespace(parent_id="one", char_start=100+page.text.index(appendix), text=appendix)
    idx = SimpleNamespace(by_id={"one":page,"two":other,"one-leaf":leaf})
    ctx = SimpleNamespace(idx=idx)
    short = approx_token_count(body.strip()) + approx_token_count(other.text)
    small = StructuredPageParams(max_tokens=short, top_k=2)
    records, _ = structured_page_budget([page,other],small,ctx)
    assert [r.source_chunk_id for r in records] == ["one","two"]
    assert records[0].text == body.strip() and records[0].pdf_pages == [1]
    assert page.text[records[0].char_start-100:records[0].char_end-100] == records[0].text
    assert sum(r.token_count for r in records) <= short
    generous, _ = structured_page_budget([page,other], small.model_copy(update={"max_tokens":2000}), ctx)
    assert [r.chunk_id for r in generous] == ["one","two"] and generous[0].text == page.text
    guarded, _ = structured_page_budget([page,other], small.model_copy(update={"protect_appendix_match":True}),ctx)
    assert not any("#excerpt" in r.chunk_id for r in guarded)


def test_missing_substantive_body_keeps_full_page():
    page = passage("a", 1, "# 제목만 있는 부분\n## 같은 페이지의 PDF 원문\n실제 내용")
    result, _ = structured_page_budget([page], StructuredPageParams(), SimpleNamespace(idx=SimpleNamespace(by_id={"a":page})))
    assert result[0].chunk_id == "a" and result[0].text == page.text


def test_interpolated_cosines_align_by_id_and_respect_filter():
    embed = Step(op="openai", params={"model":"text-embedding-3-small"})
    rep = Step(op="text")
    primary = IndexInfo("original","chunk",embed,rep,["a","b","c"],[],[0,1,2])
    alternate = IndexInfo("context","chunk",embed,rep,["b","c","a"],[],[3,4,5])
    matrix = np.array([[1,0],[0,1],[1,0],[1,0],[1,0],[0,1]],dtype=np.float32)
    idx = SimpleNamespace(indexes={"original":primary,"context":alternate}, cosine_vectors=matrix)
    ctx = SimpleNamespace(idx=idx, note={}, top_k=1, query_vector=lambda name: np.array([2.,0.]),
                          allowed_positions=lambda name:{0,1}, result=lambda cid,score,rank,*a,**kw:(cid,score))
    op=get("retrieve","interpolate_dense")
    def run(weight):
        return op.fn(None,op.parse({"index":"original","second_index":"context","second_weight":weight}),ctx)
    assert run(.75)==[("b",.75)] and run(0)==[("a",1.)] and run(.5)==[("a",.5)]
    alternate.chunk_ids[1]="different";alternate.__dict__.pop("position",None)
    with pytest.raises(ValueError):run(.5)


def test_loaded_cosine_rows_normalize_without_changing_saved_vectors():
    matrix=np.array([[3.,4.],[0.,0.]],dtype=np.float32)
    holder=SimpleNamespace(vectors=lambda:matrix)
    result=LoadedIndex.cosine_vectors.func(holder)
    np.testing.assert_allclose(result,[[.6,.8],[0.,0.]])
    np.testing.assert_array_equal(matrix,[[3.,4.],[0.,0.]])
