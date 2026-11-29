import json

import pytest

from app.records import pipeline_views, presentation, question_map, store


@pytest.fixture()
def replay(tmp_path, monkeypatch):
    records = {}
    def write(rid, files):
        root = tmp_path / rid
        for name, rows in files.items():
            path = root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        records[rid] = {"record_id": rid, "manifest": {"files": dict.fromkeys(files, {})}}
    monkeypatch.setattr(store, "get_record", records.__getitem__)
    monkeypatch.setattr(store, "file_path", lambda rid, name: tmp_path / rid / name)
    return write


def test_question_map_uses_measured_populations_and_pairs_repeats(replay):
    a = {"question_id": "q", "question": "Q", "has_gold": True, "first_gold_rank": None,
         "answer_correct": False, "context_evidence_complete": False, "context_n_matched_evidence_units": 1}
    b = {**a, "first_gold_rank": 5, "semantic_review": {"correct": True}, "answer_correct": None}
    replay("old", {"results.jsonl": [a, {**b, "repeat": 1}]})
    replay("new", {"results.jsonl": [{**a, "repeat": 1}, b, {"question_id": "extra", "error": "timeout"}],
                   "dataset.jsonl": [{"question_id": "q", "cohort": "general"}]})
    data = presentation.content("new", "question_map", baseline="old")
    assert (data["total"], data["common"]) == (3, 2)
    assert data["counts"]["coverage"] == {"partial": 2, "unknown": 1}
    assert data["common_counts"]["answer_change"] == {"answer_regressed": 1, "corrected": 1}
    assert data["common_counts"]["rank_change"] == {"regressed": 1, "improved": 1}
    assert data["items"][1]["cohort"] == "general"
    assert data["counts"]["rank_band"] == {"miss": 1, "top5": 1, "unknown": 1}
    assert [(r["before_rank_band"], r["rank_band"]) for r in data["items"]] == [
        ("top5", "miss"), ("miss", "top5"), ("unknown", "unknown")]
    filtered = presentation.content("new", "questions", baseline="old", facet="answer_change", value="corrected")
    assert filtered["total"] == 1 and filtered["items"][0]["repeat"] == 0
    assert presentation.content("new", "question_map", baseline="old") is data


def test_parallel_inputs_losses_missing_trace_and_actual_citation_mapping(replay):
    def hit(cid, page, rank):
        return {"chunk_id": cid, "source_file": "manual.pdf", "pdf_pages": [page], "rank": rank}
    a, b, c = hit("a", 2, 4), hit("b", 3, 7), hit("c", 4, 1)
    def stage(seq, op, **out):
        return {"question_id": "q", "seq": seq, "operator": op, "output": out}
    files = {"results.jsonl": [{"question_id": "q", "gold_pages": [["manual.pdf", 2], ["manual.pdf", 3]],
                                "answer": "answer [C8]"}, {"question_id": "untraced"}],
             "stages/dense_retrieval.jsonl": [stage(2, "retrieve.dense", results=[a])],
             "stages/bm25_retrieval.jsonl": [stage(3, "retrieve.bm25", results=[b])],
             "stages/fusion.jsonl": [stage(4, "fuse.rrf", results=[{**b, "rank": 1}],
                                          excluded=[{"chunk_id": "a", "reason": "beyond_top_k(1)"}])],
             "stages/context_assembly.jsonl": [stage(5, "context.budget", included=[c, {**b, "rank": 2}])],
             "stages/citation_validation.jsonl": [{**stage(6, "validate.citations", citations=[b]),
                                                  "input": {"labels": {"C1": "c", "C8": "b"}}}]}
    replay("r", files)
    view = lambda name, **kw: presentation.content("r", name, **kw)
    flow = view("question_flow", question_id="q")
    dense, sparse, fuse, context, cite = flow["stages"]
    assert dense["points"][0]["rank"] == 4
    assert sparse["parents"] == [] and sparse["loss"] is None
    assert fuse["parents"] == [dense["key"], sparse["key"]]
    assert fuse["points"][0] == {"state": "dropped", "reasons": ["beyond_top_k(1)"]}
    assert fuse["first"] == 1 and fuse["loss"] is None
    assert context["points"][1]["chunk_id"] == "b" and context["points"][1]["rank"] == 2
    assert cite["points"][1]["labels"] == ["C8"] and cite["count"] == 1
    assert all(s["count"] is None for s in view("question_flow", question_id="untraced")["stages"])
    data = view("pipeline")
    assert data["total"] == 2 and data["labeled"] == 1
    assert data["stages"][2]["ranks"] == {1: 1} and data["stages"][2]["measured"] == 1
    assert data["stages"][0]["rank_bins"] == {"4–5": 1, "miss": 0}
    assert data["stages"][0]["evidence_bins"] == {"4–5": 1, "miss": 1}
    for band in ("4–5", "miss"):
        result = view("questions", path="dense_retrieval", facet="evidence_band", value=band)
        assert [r["question_id"] for r in result["items"]] == ["q"]


def test_loss_filter_counts_questions_once_and_preserves_absent_reasons(replay):
    rows = [{"question_id": q, "question": q, "gold_chunk_ids": ["a", "b"]} for q in ["first", "second", "third"]]
    def stage(q, seq, **out):
        return {"question_id": q, "seq": seq, "output": out}
    replay("r", {"results.jsonl": rows, "stages/dense_retrieval.jsonl": [
        stage(r["question_id"], 1, results=[{"chunk_id": "a"}, {"chunk_id": "b"}]) for r in reversed(rows)],
        "stages/min_score.jsonl": [stage("second", 2, results=[], excluded=[
            {"chunk_id": "a", "reason": "below_min_score(0.2)"}]),
            stage("third", 2, results=[], excluded=[])]})
    data = presentation.content("r", "pipeline")
    stage = next(s for s in data["stages"] if s["key"] == "min_score")
    reason = "below_min_score + 기록되지 않음"
    assert (stage["measured"], stage["retained"], stage["losses"]) == (2, 0, {reason: 1, "기록되지 않음": 1})
    page = presentation.content("r", "questions", path="min_score", facet="loss", value=reason)
    assert page["total"] == 1 and page["items"][0]["question_id"] == "second"
    assert stage["loss_measured"] == 2
    assert presentation.content("r", "questions", path="min_score", facet="stage_loss", value="all")["total"] == 2
    assert presentation.content("r", "questions", path="min_score", facet="stage_band", value="miss")["total"] == 2
    flow = presentation.content("r", "question_flow", question_id="first")
    assert flow["stages"][0]["row"] == 2
    assert flow["stages"][1]["points"][0]["state"] == "unknown"


def test_legacy_result_sources_and_unmeasured_citations(replay):
    replay("legacy", {"results.jsonl": [{"question_id": "q", "has_gold": True, "answer": "[C1]",
        "output": {"retrieval": [{"chunk_id": "saved"}], "context": []}}],
        "index/chunks.jsonl": [{"chunk_id": "saved", "source_file": "manual.pdf", "pdf_pages": [8]}],
        "dataset.jsonl": [{"question_id": "q", "gold_source_file": "manual.pdf", "gold_pdf_pages": [8]}]})
    stages = presentation.content("legacy", "question_flow", question_id="q")["stages"]
    assert [s["count"] for s in stages] == [1, 0, None]
    assert stages[0]["points"][0]["page"] == 8
    assert stages[1]["loss"] == "기록되지 않음"
    assert stages[2]["measured"] is False
    assert question_map.cases(question_map.sources(store.get_record("legacy")))[("q", 0)].item["rank_band"] == "unknown"
    assert pipeline_views.aggregate.cache_info().maxsize is not None


def test_anchor_chunk_basis_and_evidence_histogram_keep_original_question_denominator(replay):
    first = {"chunk_id": "first", "source_file": "m", "pdf_pages": [2, 3]}
    anchor = {**first, "chunk_id": "anchor"}
    replay("r", {"results.jsonl": [{"question_id": "q", "gold_pages": [["m", 2], ["m", 3]],
        "retrieval_evidence_matches": [{"matched": True, "records": [anchor]}],
        "context_evidence_matches": [{"matched": True, "records": [anchor]}],
        "output": {"retrieval_stages": {"dense": [first, anchor]}, "retrieval": [first, anchor]}}]})
    agg = presentation.content("r", "pipeline")["stages"][0]
    assert agg["ranks"] == {1: 1} and agg["evidence_ranks"] == {1: 2}
    assert agg["evidence_measured"] == 2 and agg["evidence_questions"] == {1: 1}
    assert agg["evidence_bins"]["1"] == 2
    assert presentation.content("r", "questions", path="dense", facet="evidence_band", value="1")["total"] == 1
    assert presentation.content("r", "questions", path="dense", facet="evidence_rank", value="1")["total"] == 1
    flow = presentation.content("r", "question_flow", question_id="q", basis="matched_chunks")
    assert flow["matched_chunks"] == 1 and flow["gold"][0]["chunk_id"] == "anchor"
    assert [s["first"] for s in flow["stages"][:2]] == [2, 2]


def test_question_without_validation_row_can_resolve_saved_prompt_labels(replay):
    replay("r", {"results.jsonl": [{"question_id": "one"}, {"question_id": "two", "answer": "[C5]", "gold_chunk_ids": ["x"]}],
        "stages/citation_validation.jsonl": [{"question_id": "one", "output": {"citations": []}}],
        "stages/prompt_construction.jsonl": [{"question_id": "two", "output": {"labels": {"C5": "x"}}}]})
    cite = presentation.content("r", "question_flow", question_id="two")["stages"][-1]
    assert cite["row"] is None and cite["points"][0]["labels"] == ["C5"]


def test_unidentified_candidate_cannot_establish_an_exact_first_rank(replay):
    replay("r", {"results.jsonl": [{"question_id": "q", "gold_pages": [["m", 1]],
        "retrieved": [{"chunk_id": "lost-metadata"}, {"chunk_id": "hit", "source_file": "m", "pdf_pages": [1]}]}]})
    stage = presentation.content("r", "question_flow", question_id="q")["stages"][0]
    assert stage["points"][0]["rank"] == 2 and stage["points"][0]["earlier_unknown"]
    assert stage["first"] is None
    agg = presentation.content("r", "pipeline")["stages"][0]
    assert agg["retained"] == agg["measured"] == 1 and not agg["ranks"] and not agg["evidence_ranks"]
    assert agg["rank_bins"] == agg["evidence_bins"] == {"miss": 0}
