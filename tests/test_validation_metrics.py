import pytest

from app.config import ContextConfig
from app.core.generation.context import assemble_context
from app.core.validation.citations import validate
from app.evaluation import metrics
from app.schemas.models import Chunk, ContextRecord, SearchResult


def ctx(cid, pages=(10,), printed=("5",), models=("MFC-A100DW",)):
    return ContextRecord(chunk_id=cid, source_file="m.pdf", pdf_pages=list(pages), printed_pages=list(printed),
                         section_title="s", applicable_models=list(models), text="t", token_count=1)


def test_valid_citation():
    rep = validate("후면 커버를 엽니다 [C1]", {"C1": "a"}, [ctx("a")], ["MFC-A100DW"])
    assert rep.status == "valid" and rep.citations[0].pdf_page == 10


def test_invented_label_detected():
    rep = validate("정답입니다 [C1][C7]", {"C1": "a"}, [ctx("a")])
    assert rep.status == "invalid_citation"
    assert [c.exists_in_context for c in rep.citations] == [True, False]


def test_wrong_page_detected():
    rep = validate("자세한 내용은 99페이지 참조 [C1]", {"C1": "a"}, [ctx("a")])
    assert rep.status == "invalid_citation"
    assert validate("5페이지 참조 [C1]", {"C1": "a"}, [ctx("a")]).status == "valid"   # 인쇄 페이지 OK


def test_model_mismatch_and_insufficient():
    assert validate("x [C1]", {"C1": "a"}, [ctx("a")], ["MFC-B200DW"]).status == "model_mismatch"
    assert validate("[근거 부족] 매뉴얼에서 확인할 수 없습니다", {}, []).status == "insufficient_evidence"
    assert validate("그냥 답", {}, []).status == "no_citation"


def _sr(cid, text, rank):
    return SearchResult(chunk_id=cid, document_id="d", source_file="m.pdf", pdf_page=1, pdf_pages=[1],
                        section_title="s", text=text, score=1.0, rank=rank, retrieval_method="dense")


def test_context_assembly_dedupe_topk_budget():
    res = [_sr("a", "용지 걸림 해결 절차", 1), _sr("a", "용지 걸림 해결 절차", 2), _sr("b", "걸림 해결", 3),
           _sr("c", "토너 " * 50, 4), _sr("d", "드럼", 5), _sr("e", "팩스", 6)]
    chunks = {r.chunk_id: Chunk(chunk_id=r.chunk_id, document_id="d", source_file="m.pdf", pdf_pages=[1],
                                printed_pages=["1"], section_title="s", text=r.text, char_start=i, char_end=i + 1,
                                token_count=1, chunk_index=i, method="fixed") for i, r in enumerate(res)}
    sel, exc = assemble_context(res, chunks, ContextConfig(top_k=2, max_tokens=20, dedupe=True))
    assert [c.chunk_id for c in sel] == ["a", "d"]
    reasons = {e.chunk_id: e.reason for e in exc}
    assert reasons["b"].startswith("text_contained_in") and reasons["c"].startswith("token_budget")
    assert reasons["e"].startswith("beyond_top_k")


def test_metrics():
    gold = {("m.pdf", 5)}
    ret = [{"source_file": "m.pdf", "pdf_pages": [1]}, {"source_file": "x.pdf", "pdf_pages": [5]},
           {"source_file": "m.pdf", "pdf_pages": [4, 5]}]
    rank = metrics.first_relevant_rank(ret, gold)
    assert rank == 3                                          # 다른 파일의 같은 페이지 번호는 정답 아님
    assert metrics.hit_at_k(rank, 3) and not metrics.hit_at_k(rank, 1)
    assert metrics.reciprocal_rank(rank, 5) == pytest.approx(1 / 3)
    assert metrics.reciprocal_rank(rank, 2) == 0
    assert metrics.recall_at_k(ret, gold | {("m.pdf", 9)}, 3) == 0.5
    assert metrics.ndcg_at_k(ret, gold, 3) == pytest.approx(0.5)
