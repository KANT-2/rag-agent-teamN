"""Physical-page attribution survives retrieval chunk merging and saved indexes."""
from __future__ import annotations

import copy
from dataclasses import replace

import pytest

from app.config import ChunkingSpec
from app.core.chunking.stream import build_stream
from app.core.generation.prompts import format_context
from app.core.validation.citations import validate
from app.pipeline.chunk_levels import build_levels
from app.pipeline.index_store import LoadedIndex, load_index
from app.pipeline.page_boundaries import (
    load_page_boundaries,
    preserve_page_boundaries,
    split_page_contexts,
    stream_document,
)
from app.schemas.models import ContextRecord, Document, DocumentPage


def example(texts=("General introduction on the first page.", "The submission deadline is December 31.")):
    document = Document(document_id="policy", source_file="policy.pdf", title="Policy", page_count=len(texts), sha256="0" * 64)
    pages = [DocumentPage(document_id="policy", source_file="policy.pdf", pdf_page=i + 1, printed_page=("i" if i == 0 else str(i)),
                          section_path=["Policy"], section_title="Policy", text=text, raw_text=text)
             for i, text in enumerate(texts)]
    stream = build_stream(document, pages, skip_front_matter=False)
    spec = ChunkingSpec.model_validate({"skip_front_matter": False, "levels": [{"name": "chunk", "steps": [
        {"op": "split_pages"}, {"op": "merge_small", "params": {"min_size": 200}}]}]})
    units = build_levels(stream, spec)
    saved = stream_document(stream)
    row = {"index_version": "idx_policy", "work_id": None, "trace_id": None, "pipeline": {"chunking": spec.model_dump()}}
    index = LoadedIndex("idx_policy", units, {u.chunk_id: u for u in units}, row["pipeline"], {"chunk": None}, {}, [],
                        {"policy": stream.text}, load_page_boundaries(row, [saved], units), {"policy.pdf": "policy"})
    unit = units[0]
    context = ContextRecord(chunk_id=unit.chunk_id, source_file=unit.source_file, pdf_pages=unit.pdf_pages,
                            printed_pages=unit.printed_pages, section_title=unit.section_title, applicable_models=[],
                            text=unit.text, token_count=unit.token_count, char_start=unit.char_start, char_end=unit.char_end)
    parsed = {"documents": [document.model_dump()], "rows": [page.model_dump() for page in pages]}
    return stream, spec, units, saved, row, index, context, parsed


def test_merged_chunk_keeps_retrieval_unit_but_cites_second_physical_page():
    stream, _, units, _, _, index, context, _ = example()
    before = units[0].model_dump()
    records = split_page_contexts([context], index)
    assert len(units) == 1 and units[0].pdf_pages == [1, 2]
    assert [record.pdf_pages for record in records] == [[1], [2]]
    assert [record.printed_pages for record in records] == [["i"], ["1"]]
    assert all(record.citation_source_chunk_id == context.chunk_id for record in records)
    assert all(record.expanded_from == [context.chunk_id] for record in records)
    for record in records:
        assert stream.text[record.char_start:record.char_end] == record.text
    prompt, labels = format_context(records)
    assert "PDF page 2" in prompt
    report = validate("The deadline is December 31. [C2]", labels, records)
    assert report.status == "valid" and report.citations[0].pdf_page == 2
    assert report.citations[0].printed_page == "1"
    assert units[0].model_dump() == before


def test_equal_text_on_two_pages_is_not_located_by_first_substring_match():
    stream, _, _, _, _, index, context, _ = example(("Identical content on both pages.",) * 2)
    records = split_page_contexts([context], index)
    assert len(records) == 2 and records[0].text == records[1].text
    assert records[0].char_start == 0 and records[1].char_start == stream.page_starts[2]
    assert records[0].chunk_id != records[1].chunk_id


def test_partial_overlapping_span_preserves_exact_page_intersections():
    stream, _, _, _, _, index, context, _ = example()
    start, end = 5, len(stream.text) - 6
    partial = context.model_copy(update={"char_start": start, "char_end": end, "text": stream.text[start:end].strip(),
                                         "expanded_from": ["retrieved-child"]})
    records = split_page_contexts([partial], index)
    assert records[0].char_start == start and records[-1].char_end == end
    assert all(record.expanded_from == ["retrieved-child", context.chunk_id] for record in records)
    assert "".join(record.text for record in records) == stream.text[start:end].replace("\n", "")


@pytest.mark.parametrize("corrected_end", [False, True])
def test_truncated_context_does_not_attribute_unseen_later_pages(corrected_end):
    stream, _, _, _, _, index, context, _ = example(("Page one contains the opening.", "Page two contains the conclusion.", "Unseen third page."))
    limit = stream.page_starts[2] + 10
    text = stream.text[:limit] + "…"
    truncated = context.model_copy(update={"text": text, "char_end": limit if corrected_end else len(stream.text)})
    records = split_page_contexts([truncated], index)
    assert [record.pdf_pages for record in records] == [[1], [2]]
    assert records[-1].char_end == limit and records[-1].text.endswith("…")
    assert records[-1].text[:-1] == stream.text[records[-1].char_start:limit]


@pytest.mark.parametrize("change", ["modified_text", "missing_offsets", "bad_offsets", "missing_boundaries", "wrong_source"])
def test_uncertain_alignment_stays_multi_page_for_validator(change):
    _, _, _, _, _, index, context, _ = example()
    if change == "modified_text":
        context = context.model_copy(update={"text": "An unverified rewrite of this content."})
    elif change == "missing_offsets":
        context = context.model_copy(update={"char_start": None, "char_end": None})
    elif change == "bad_offsets":
        context = context.model_copy(update={"char_end": 100000})
    elif change == "missing_boundaries":
        index = replace(index, page_boundaries={})
    else:
        context = context.model_copy(update={"source_file": "unrelated.pdf"})
    assert split_page_contexts([context], index) == [context]
    assert split_page_contexts([context], index)[0] is context


def test_single_page_context_is_byte_identical_and_same_object():
    _, _, _, _, _, index, context, _ = example()
    single = context.model_copy(update={"pdf_pages": [2], "printed_pages": ["1"]})
    before = single.model_dump_json()
    assert split_page_contexts([single], index)[0] is single
    assert single.model_dump_json() == before


def test_slice_ids_do_not_collide_with_a_selected_existing_context():
    _, _, _, _, _, index, context, _ = example()
    first_id = split_page_contexts([context], index)[0].chunk_id
    single = context.model_copy(update={"chunk_id": first_id, "pdf_pages": [1]})
    records = split_page_contexts([context, single], index)
    assert len({record.chunk_id for record in records}) == 3
    assert records[-1] is single


def test_prepared_documents_gain_labels_only_after_exact_source_reconstruction():
    _, spec, _, saved, _, _, _, parsed = example()
    old = [{key: value for key, value in saved.items() if key not in ("page_starts", "page_labels")}]
    upgraded = preserve_page_boundaries(old, parsed, spec)
    assert upgraded[0]["page_starts"] == saved["page_starts"]
    assert upgraded[0]["page_labels"] == {1: "i", 2: "1"}
    changed = copy.deepcopy(parsed)
    changed["rows"][1]["text"] = "A changed parsing result must not replace the saved index source."
    assert preserve_page_boundaries(old, changed, spec) == old
    assert "page_starts" not in old[0]


def save_work_output(work_id, attempt_id, stage, config, payload, inputs):
    from app.storage import db
    from app.storage.models import WorkOutput
    db.add(WorkOutput(work_id=work_id, attempt_id=attempt_id, stage=stage, config=config, payload=payload,
                      summary={}, inputs=inputs, started_at="2026-01-01T00:00:00Z", completed_at="2026-01-01T00:00:01Z"))


def test_old_index_follows_its_embed_inputs_not_current_or_other_work(lab_env):
    _, spec, units, saved, row, _, _, parsed = example()
    old = [{key: value for key, value in saved.items() if key not in ("page_starts", "page_labels")}]
    old_chunk_doc = {key: value for key, value in saved.items() if key != "page_labels"}
    row = {**row, "work_id": "own-work"}
    save_work_output("own-work", "original-parse", "parse", {}, parsed, {})
    save_work_output("own-work", "original-chunk", "chunking", spec.model_dump(),
                     {"documents": [old_chunk_doc], "rows": [unit.model_dump() for unit in units]}, {"parse": "original-parse"})
    save_work_output("own-work", "original-embed", "embed", {}, {"index_version": row["index_version"]}, {"chunking": "original-chunk"})
    save_work_output("own-work", "current-chunk", "chunking", spec.model_dump(),
                     {"documents": [{**old_chunk_doc, "text": "New unrelated work output"}], "rows": []}, {})
    save_work_output("other-work", "foreign-embed", "embed", {}, {"index_version": row["index_version"]}, {"chunking": "current-chunk"})
    boundaries = load_page_boundaries(row, old, units)
    assert [page.pdf_page for page in boundaries["policy"]] == [1, 2]
    assert [page.printed_page for page in boundaries["policy"]] == ["i", "1"]
    assert load_page_boundaries({**row, "work_id": "other-work"}, old, units) == {}
    assert "page_starts" not in old[0]


def test_old_index_rejects_work_source_or_chunk_drift(lab_env):
    _, spec, units, saved, row, _, _, _ = example()
    old = [{key: value for key, value in saved.items() if key not in ("page_starts", "page_labels")}]
    row = {**row, "work_id": "own-work"}
    changed_rows = [unit.model_dump() for unit in units]
    changed_rows[0]["char_end"] -= 1
    save_work_output("own-work", "changed-chunk", "chunking", spec.model_dump(),
                     {"documents": [saved], "rows": changed_rows}, {})
    save_work_output("own-work", "own-embed", "embed", {}, {"index_version": row["index_version"]}, {"chunking": "changed-chunk"})
    assert load_page_boundaries(row, old, units) == {}


def test_old_shared_index_rebuilds_only_its_traced_parse_archive(lab_env):
    from app.observability.tracer import Tracer
    from app.storage.artifacts import write_jsonl
    _, _, units, saved, row, _, _, parsed = example()
    old = [{key: value for key, value in saved.items() if key not in ("page_starts", "page_labels")}]
    path = "parsed/policy__saved-source.jsonl"
    write_jsonl(path, parsed["rows"])
    trace = Tracer(stage_type="offline", trace_id="own-index-trace")
    with trace.stage("pdf_parsing") as stage:
        stage.output = {"document": parsed["documents"][0], "artifact": path}
    row = {**row, "trace_id": trace.trace_id}
    bounds = load_page_boundaries(row, old, units)
    assert [page.pdf_page for page in bounds["policy"]] == [1, 2]
    assert load_page_boundaries({**row, "trace_id": "unrelated-trace"}, old, units) == {}
    changed = copy.deepcopy(parsed["rows"])
    changed[-1]["text"] = "Changed archived content."
    write_jsonl(path, changed)
    assert load_page_boundaries(row, old, units) == {}


def test_actual_index_build_persists_page_coordinates_without_external_embeddings(lab_env, test_cfg):
    from app.pipeline.offline import build_index
    from app.storage.artifacts import read_jsonl
    built = build_index(test_cfg, pdfs=[lab_env / "data/pdfs/sample_manual.pdf"])
    documents = read_jsonl(f"indexes/{built.index_version}/docs.jsonl")
    assert all(document["page_starts"] and document["page_labels"] for document in documents)
    loaded = load_index(built.index_version)
    assert loaded.source_documents == {"sample_manual.pdf": "sample_manual"}
    assert [page.pdf_page for page in loaded.page_boundaries["sample_manual"]] == [2, 3, 4, 5]
