"""파서 어댑터, 설정 직렬화·검증 범위, 벡터 ↔ 원문 출처 매핑."""
from __future__ import annotations

import numpy as np
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.config import PipelineConfig
from app.core.chunking.stream import build_stream
from app.core.parsing.pymupdf_parser import parse_pdf
from app.storage.artifacts import read_array, read_jsonl


@pytest.mark.parametrize("parser", ["pymupdf", "pdfplumber", "pymupdf4llm"])
def test_every_parser_keeps_page_structure(lab_env, parser):
    pdf = lab_env / "data" / "pdfs" / "sample_manual.pdf"
    document, pages = parse_pdf(pdf, parser)
    assert document.page_count == len(pages) == 5
    jam = pages[1]
    # 머리말 경로는 분리되고, 섹션·인쇄 쪽 라벨은 파서와 관계없이 같다
    assert jam.breadcrumb[:2] == ["Home", "문제 해결"]
    assert "Home >" not in jam.text
    assert jam.section_title == "용지 걸림" and jam.printed_page == "1"
    assert "후면 커버" in jam.text.replace(" ", " ")
    assert not jam.text.rstrip().endswith("\n1")


def page_chunks(stream, size: int) -> list:
    from app.pipeline.chunk_levels import build_levels

    cfg = PipelineConfig.model_validate({"chunking": {"levels": [{"name": "chunk", "steps": [
        {"op": "split_pages"}, {"op": "recursive", "params": {"size": size, "overlap": 0}}]}]}})
    return build_levels(stream, cfg.chunking)


def test_page_chunking_never_crosses_pages(lab_env):
    pdf = lab_env / "data" / "pdfs" / "sample_manual.pdf"
    stream = build_stream(*parse_pdf(pdf))
    chunks = page_chunks(stream, 1000)
    assert chunks and all(len(c.pdf_pages) == 1 for c in chunks)
    assert len(page_chunks(stream, 40)) > len(chunks)  # 긴 쪽은 쪽 안에서 다시 나뉜다


def test_config_round_trips_and_rejects_out_of_range_values():
    cfg = PipelineConfig.model_validate({
        "parse": {"op": "pdfplumber"},
        "chunking": {"levels": [{"name": "chunk", "steps": [
            {"op": "split_pages"}, {"op": "recursive", "params": {"separators": ["\n", "。"]}}]}]},
        "generation": {"op": "openai", "params": {"temperature": None}}})
    again = PipelineConfig.from_yaml_str(cfg.to_yaml())
    assert again == cfg and again.config_hash() == cfg.config_hash()
    leaf = [{"name": "chunk", "steps": [{"op": "recursive", "params": {"size": 100, "overlap": 100}}]}]
    for bad in ({"retrieval": [{"name": "s", "retrievers": [{"op": "dense", "params": {"index": "chunk"}}],
                                "top_k": 0}]},
                {"generation": {"op": "openai", "params": {"temperature": 3}}},
                {"context": {"op": "budget", "params": {"top_k": 0}}},
                {"parse": {"op": "ocr"}},
                {"chunking": {"levels": leaf}},
                {"post": [{"op": "expand_parent"}]},                      # 부모 계층이 없다
                {"retrieval": [{"name": "s", "retrievers": [{"op": "bm25", "params": {"b": 2}}]}]},
                {"chunk": {"chunk_size": 600}}):                          # 예전 v1 형식은 받지 않는다
        with pytest.raises(ValidationError):
            PipelineConfig.model_validate(bad)


def test_operator_schemas_expose_limits(lab_env):
    from app.api.routes.pipeline import operator_catalog

    cat = operator_catalog()
    ops = {(o["slot"], o["name"]): o for o in cat["operators"]}
    bm25 = ops[("retrieve", "bm25")]["schema"]["properties"]
    assert bm25["b"]["minimum"] == 0 and bm25["b"]["maximum"] == 1
    assert ops[("chunk", "recursive")]["schema"]["properties"]["size"]["maximum"] == 20000
    assert {n for s, n in ops if s == "parse"} == {"pymupdf", "pdfplumber", "pymupdf4llm", "layout", "manual"}
    assert ops[("retrieve", "dense")]["needs_embedding"] and ops[("post", "expand_parent")]["result_level"] == "parent"


def test_vector_rows_map_back_to_chunks_and_source(lab_env, test_cfg):
    from app.api.routes import indexes
    from app.pipeline.index_store import load_index, rows_for_chunks, vector_provenance
    from app.pipeline.offline import build_index
    from app.pipeline.online import run_query

    iv = build_index(test_cfg).index_version
    chunks = read_jsonl(f"indexes/{iv}/chunks.jsonl")
    manifest = read_jsonl(f"indexes/{iv}/vector_manifest.jsonl")
    vectors = read_array(f"indexes/{iv}/vectors.npy")
    assert len(chunks) == len(manifest) == vectors.shape[0]
    assert [m["vector_row"] for m in manifest] == list(range(len(chunks))) == [c["vector_row"] for c in chunks]
    idx = load_index(iv)
    for m, c in zip(manifest, idx.leaf_units()):
        assert m["chunk_id"] == c.chunk_id and m["source_file"] == c.source_file
        assert (m["char_start"], m["char_end"]) == (c.char_start, c.char_end)
        assert m["search_text"] == idx.index_text("chunk", c.chunk_id)

    row = len(chunks) // 2
    prov = vector_provenance(iv, [row])[0]
    assert prov["chunk"]["chunk_id"] == chunks[row]["chunk_id"]
    assert np.allclose(prov["head"], vectors[row][:8], atol=1e-4)
    assert rows_for_chunks(iv, [chunks[row]["chunk_id"]]) == [row]

    out = run_query("MFC-B200DW 용지 걸림", test_cfg, iv, generate=False)
    for hit in out["retrieval"]:
        assert idx.leaf_units()[hit["vector_row"]].chunk_id == hit["chunk_id"]
        assert hit["char_start"] is not None and hit["char_end"] > hit["char_start"]

    assert indexes.index_vector(iv, row, "local")["vector_row"] == row
    with pytest.raises(HTTPException) as out_of_range:
        indexes.index_vector(iv, len(chunks), "local")
    assert out_of_range.value.status_code == 416
    listed = indexes.index_provenance(iv, [chunks[0]["chunk_id"], chunks[1]["chunk_id"]], "local")
    assert [p["vector_row"] for p in listed] == [0, 1]
    with pytest.raises(HTTPException):
        indexes.index_provenance(iv, ["no-such-chunk"], "local")


def test_page_api_and_chunk_versions_accept_parser_choice(lab_env):
    from fastapi.testclient import TestClient

    from app.api.main import app
    from app.api.routes import documents
    from tests.conftest import save_version

    filename = documents.documents()[0]
    page = documents.document_page(filename, 2, parser="pdfplumber")
    assert page["page"].section_title == "용지 걸림"
    client = TestClient(app)
    parse = save_version(client, "pdf", filename=filename, parse={"op": "pymupdf4llm"})
    chunking = {"levels": [{"name": "chunk", "steps": [{"op": "split_pages"}, {"op": "recursive"}]}]}
    chunk = save_version(client, "chunking", source=parse, chunking=chunking)
    result = client.get("/api/data/versions/chunking/result",
                        params={"kind": "version", "record_id": chunk["record_id"]}).json()
    assert result["settings"]["parse"]["op"] == "pymupdf4llm"
    assert result["rows"] and all(row["method"] == "split_pages+recursive" for row in result["rows"])


def test_pdf_versions_execute_custom_registered_parser(lab_env):
    from fastapi.testclient import TestClient
    from pydantic import BaseModel

    from app import operators
    from app.api.main import app
    from tests.conftest import save_version

    class Params(BaseModel):
        marker: str

    def marked(path, params, context):
        document, pages = parse_pdf(path)
        for page in pages:
            page.text = params.marker + page.text
        return document, pages

    client = TestClient(app)
    with operators.registered(operators.Operator("parse", "test_marker", "테스트 파서", Params, marked)):
        version = save_version(client, "pdf", filename="sample_manual.pdf",
                               parse={"op": "test_marker", "params": {"marker": "확인 "}})
        page = client.get("/api/labs/history/pdf/result", params={**version, "pdf_page": 2})
        assert page.is_success, page.text
        assert page.json()["result"]["rows"][0]["text"].startswith("확인 ")
        assert page.json()["settings"]["parse"] == {"op": "test_marker", "params": {"marker": "확인 "}}
