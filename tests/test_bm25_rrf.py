import math

import pytest

from app.core.fusion.rrf import rrf_fuse
from app.core.retrieval.bm25 import BM25Index
from app.core.retrieval.tokenizer import tokenize

DOCS = [["용지", "걸림", "해결", "용지"], ["토너", "교체"], ["무선", "설정", "네트워크", "설정"],
        ["드럼", "교체", "청소"], ["용지", "급지", "불량"], ["팩스", "전송"]]


def test_bm25_hand_calculation():
    bm = BM25Index([str(i) for i in range(len(DOCS))], DOCS, k1=1.5, b=0.75)
    n, df, tf, dl = 6, 2, 2, 4
    avgdl = sum(map(len, DOCS)) / 6
    idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
    expected = idf * tf * 2.5 / (tf + 1.5 * (1 - 0.75 + 0.75 * dl / avgdl))
    assert bm.score(["용지"], 0) == pytest.approx(expected)


def test_bm25_matches_rank_bm25_okapi():
    rank_bm25 = pytest.importorskip("rank_bm25")
    ref = rank_bm25.BM25Okapi(DOCS, k1=1.5, b=0.75)
    bm = BM25Index([str(i) for i in range(len(DOCS))], DOCS, k1=1.5, b=0.75, idf_variant="okapi")
    q = ["용지", "걸림"]  # 모든 질의어 df < N/2 → rank_bm25 의 epsilon 보정이 개입하지 않음
    for i, s in enumerate(ref.get_scores(q)):
        assert bm.score(q, i) == pytest.approx(s)


def test_bm25_search_contributions_and_filter():
    bm = BM25Index([f"c{i}" for i in range(len(DOCS))], DOCS)
    res = bm.search(["용지", "걸림"], top_k=3)
    assert res[0]["chunk_id"] == "c0"
    assert sum(v["score"] for v in res[0]["contributions"].values()) == pytest.approx(res[0]["score"], abs=1e-3)
    assert [r["chunk_id"] for r in bm.search(["용지"], 5, allowed={4})] == ["c4"]


def test_tokenizer_protects_models_and_codes():
    toks = tokenize("MFC-L2800DW 에서 TS-05 오류와 용지가 걸렸습니다")
    assert "MFC-L2800DW" in toks and "TS-05" in toks
    assert "용지" in toks and "가" not in toks


def test_rrf_formula_and_order():
    fused = rrf_fuse({"dense": ["A", "B", "C"], "bm25": ["B", "D", "A"]}, k=60)
    s = {f["chunk_id"]: f["rrf_score"] for f in fused}
    assert s["A"] == pytest.approx(1 / 61 + 1 / 63)
    assert s["B"] == pytest.approx(1 / 62 + 1 / 61)
    assert s["D"] == pytest.approx(1 / 62)
    assert [f["chunk_id"] for f in fused][:2] == ["B", "A"]
    assert fused[0]["ranks"] == {"dense": 2, "bm25": 1}


def test_rrf_no_duplicates_and_weights():
    fused = rrf_fuse({"dense": ["A", "A", "B"], "bm25": ["A"]}, k=10, weights={"bm25": 2.0})
    ids = [f["chunk_id"] for f in fused]
    assert len(ids) == len(set(ids)) == 2
    assert fused[0]["rrf_score"] == pytest.approx(1 / 11 + 2 / 11)
