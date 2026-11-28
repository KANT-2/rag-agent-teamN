"""Regression checks for evidence preservation; all data and embeddings are local fixtures."""
from types import SimpleNamespace

import pytest

from app.config import PipelineConfig, Step
from app.core.generation.context import assemble_context
from app.core.retrieval.bm25 import BM25Index
from app.core.retrieval.tokenizer import protected_tokens, tokenize
from app.operators.post_ops import ClauseCoverageParams, MMRParams, clause_coverage, mmr
from app.operators.retrieve_ops import BM25Params, RRFParams, _bm25_queries, bm25, rrf
from app.pipeline.operator_io import SLOT_IO, post_audit
from app.schemas.models import SearchQuery, SearchResult


def hit(cid, text="example", rank=1, score=1.0, **kw):
    return SearchResult(chunk_id=cid, document_id="manual", source_file="manual.pdf", pdf_page=1,
                        pdf_pages=[1], printed_pages=["1"], section_title="section", text=text,
                        rank=rank, score=score, retrieval_method="test", **kw)


@pytest.mark.parametrize("text,expected", [
    ("MFC-T930DW에서", "MFC-T930DW"), ("mfc-l2805dw의", "MFC-L2805DW"),
    ("TS-05에서", "TS-05"), ("ts-05 오류", "TS-05"), ("DCP T730DW는", "DCP-T730DW"),
])
def test_attached_korean_particles_keep_atomic_identifiers(text, expected):
    tokens, rest = protected_tokens(text)
    assert expected in tokens
    assert expected.lower() not in rest.lower()


def test_identifiers_do_not_match_inside_longer_ascii_identifiers():
    tokens, _ = protected_tokens("XMFC-T930DW MFC-T930DWXYZ ATS-0500 TS-05X")
    assert tokens == []


def test_atomic_identifier_and_korean_content_words_coexist():
    tokens = tokenize("MFC-T930DW에서 ts-05라는 오류와 용지 걸림이 생겼습니다")
    assert {"MFC-T930DW", "TS-05", "오류", "용지"} <= set(tokens)


def test_optional_bm25_features_do_not_change_serialized_defaults():
    params = BM25Params().model_dump()
    assert not {"split_clauses", "max_clauses", "min_clause_tokens", "model_terms"}.intersection(params)
    assert RRFParams().model_dump() == {"k": 60}


def test_clause_queries_keep_original_and_reject_weak_duplicate_parts():
    p = BM25Params(tokenizer="whitespace", split_clauses=True, max_clauses=2)
    text = "용지 걸림 해결, 무선 네트워크 암호 변경, 무선 네트워크 암호 변경, 네?"
    queries = _bm25_queries(text, p, [])
    assert queries[0][1] == text and len(queries) == 3
    assert len({frozenset(x[2]) for x in queries}) == len(queries)
    assert _bm25_queries("용지 걸림 해결?", p, []) == [("full", "용지 걸림 해결?", ["용지", "걸림", "해결?"])]
    assert len(_bm25_queries("용지 걸림 해결, 네?", p, [])) == 1
    assert len(_bm25_queries("용지 걸림 해결, 무선 네트워크 암호 변경", p.model_copy(update={"max_clauses": 1}), [])) == 2


def test_model_terms_are_removed_only_when_the_filter_is_applied():
    p = BM25Params(model_terms="filter_only")
    text = "MFC-T930DW에서 용지 걸림"
    assert "MFC-T930DW" in _bm25_queries(text, p, [])[0][2]
    assert "MFC-T930DW" not in _bm25_queries(text, p, ["MFC-T930DW"])[0][2]


def test_clause_bm25_retains_auditable_distinct_evidence():
    texts = ["용지 걸림 해결", "무선 네트워크 암호 변경", "토너 교체 준비"]
    ids = ["paper", "network", "toner"]
    index = BM25Index(ids, [t.split() for t in texts])
    ctx = SimpleNamespace(top_k=3, model_filter=[], note={}, allowed_positions=lambda _: None,
        idx=SimpleNamespace(bm25=lambda *args: index, indexes={"chunk": SimpleNamespace(chunk_ids=ids)}),
        result=lambda cid, score, rank, method, details, **kw: hit(cid, texts[ids.index(cid)], rank, score, details=details))
    out = bm25(SearchQuery(raw_question="", normalized="용지 걸림 해결, 무선 네트워크 암호 변경"),
               BM25Params(tokenizer="whitespace", split_clauses=True), ctx)
    assert {h.chunk_id for h in out} >= {"paper", "network"}
    assert {h.chunk_id for h in out if any(m["rank"] == 1 and m["coverage"] == 1 for m in h.details["clause_hits"])} == {"paper", "network"}
    assert ctx.note["queries"][0]["label"] == "full"


def clause(query="second clause", coverage=1.0, matched=None):
    return {"query": query, "rank": 1, "score": 4.0, "coverage": coverage,
            "matched_tokens": matched if matched is not None else ["network", "password", "change"]}


def test_fusion_preserves_supported_clause_candidate_within_hard_cap():
    lists = {"dense": [hit("a"), hit("b", rank=2)],
             "bm25": [hit("b"), hit("a", rank=2), hit("answer", rank=3, details={"clause_hits": [clause()]})]}
    ctx = SimpleNamespace(top_k=2, weights={}, note={})
    normal = rrf(lists, RRFParams(), ctx)
    assert {h.chunk_id for h in normal} == {"a", "b"}
    assert ctx.note["excluded"][0]["chunk_id"] == "answer"
    saved = rrf(lists, RRFParams(preserve_clause_hits=True), ctx)
    assert len(saved) == 2 and "answer" in {h.chunk_id for h in saved}
    assert next(h for h in saved if h.chunk_id == "answer").details["clause_hits"]


def test_clause_coverage_rejects_weak_winners_and_limits_promotions():
    hits = [hit("weak", details={"clause_hits": [clause(coverage=0.2, matched=["password"])]}),
            hit("strong", rank=2, details={"clause_hits": [clause()]}),
            hit("other", rank=3, details={"clause_hits": [clause(query="third clause")]})]
    ctx = SimpleNamespace(note={})
    out = clause_coverage(hits, ClauseCoverageParams(max_promotions=1), ctx)
    assert [h.chunk_id for h in out] == ["strong", "weak", "other"]
    assert len(ctx.note["coverage_promotions"]) == 1
    assert out[0].details["coverage_from_rank"] == 2


def test_mmr_metadata_and_trace_use_actual_stage_rank_changes():
    before = [hit("a", "same words", 1, 1.0), hit("b", "same words", 2, 0.9), hit("c", "different topic", 3, 0.8)]
    out = mmr(before, MMRParams(lambda_=0.3), SimpleNamespace())
    assert [h.chunk_id for h in out] == ["a", "c", "b"]
    assert out[1].details["rank_change"] == 1 and out[2].details["rank_change"] == -1
    audit = post_audit(before, out, Step(op="mmr"))
    assert SLOT_IO["post"].summary(out, audit, (before,))["moved"] == 2
    # A later limit must not reuse MMR's earlier rank_change values.
    limited = out[:2]
    audit = post_audit(out, limited, Step(op="limit", params={"top_k": 2}))
    assert SLOT_IO["post"].summary(limited, audit, (out,))["moved"] == 0
    assert audit["excluded"][0]["reason"] == "beyond_limit_top_k(2)"


def test_context_replaces_subset_without_losing_new_evidence_or_budget():
    short = hit("short", "전원을 끕니다.")
    long = hit("long", "전원을 끕니다. 플러그를 뽑고 10분 기다립니다.", rank=2)
    records, excluded = assemble_context([short, long], {}, top_k=1, max_tokens=100)
    assert len(records) == 1 and "10분" in records[0].text
    assert excluded[0].reason == "replaced_by_superset:long"
    assert sum(r.token_count for r in records) <= 100


def test_context_does_not_dedupe_different_model_or_section_evidence():
    a = hit("a", "전원을 끕니다.", applicable_models=["A"])
    b = hit("b", "전원을 끕니다.", rank=2, applicable_models=["B"])
    records, _ = assemble_context([a, b], {}, top_k=2, max_tokens=100)
    assert len(records) == 2
    b = b.model_copy(update={"applicable_models": ["A"], "section_title": "different section"})
    records, _ = assemble_context([a, b], {}, top_k=2, max_tokens=100)
    assert len(records) == 2


def test_pipeline_context_keeps_fusion_and_post_exclusion_reasons(lab_env, test_cfg):
    from app.pipeline.offline import build_index
    from app.pipeline.online import run_query
    from app.storage import trace_records
    from app.storage.artifacts import read_json

    data = test_cfg.model_dump()
    data["retrieval"] = [{"name": "search", "retrievers": [
        {"op": "dense", "params": {"index": "chunk", "top_k": 8}},
        {"op": "bm25", "params": {"index": "chunk", "top_k": 8}}], "fuse": {"op": "rrf"}, "top_k": 2}]
    data["post"] = [{"op": "mmr", "params": {"top_k": 1}}]
    cfg = PipelineConfig.model_validate(data)
    iv = build_index(cfg).index_version
    out = run_query("용지 무선 토너 드럼", cfg, iv, generate=False, include_context=True)
    assert "error" not in out, out.get("error")
    reasons = [e["reason"] for e in out["excluded"]]
    assert any("beyond_fusion_top_k(2)" in reason for reason in reasons)
    assert any("beyond_mmr_top_k(1)" in reason for reason in reasons)
    stages = {s["stage_name"]: s for s in trace_records.load_stages(out["trace_id"])}
    ref = stages["context_assembly"]["output_reference"]
    saved = ref.get("inline") or read_json(ref["artifact"])
    assert saved["excluded"] == out["excluded"]
