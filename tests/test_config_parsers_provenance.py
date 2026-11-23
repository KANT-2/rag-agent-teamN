"""파서 어댑터, 설정 직렬화·검증 범위, 벡터 ↔ 원문 출처 매핑."""
from __future__ import annotations

import numpy as np
import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError

from app.config import ChunkConfig, ParseConfig, PipelineConfig
from app.core.chunking.chunkers import chunk_stream, search_text
from app.core.chunking.stream import build_stream
from app.core.parsing.pymupdf_parser import parse_pdf
from app.storage.artifacts import read_array, read_jsonl


@pytest.mark.parametrize("parser", ["pymupdf", "pdfplumber", "pymupdf4llm"])
def test_every_parser_keeps_page_structure(lab_env, parser):
    pdf = lab_env / "data" / "pdfs" / "sample_manual.pdf"
    document, pages = parse_pdf(pdf, ParseConfig(parser=parser))
    assert document.page_count == len(pages) == 5
    jam = pages[1]
    # 머리말 경로는 분리되고, 섹션·인쇄 쪽 라벨은 파서와 관계없이 같다
    assert jam.breadcrumb[:2] == ["Home", "문제 해결"]
    assert "Home >" not in jam.text
    assert jam.section_title == "용지 걸림" and jam.printed_page == "1"
    assert "후면 커버" in jam.text.replace(" ", " ")
    assert not jam.text.rstrip().endswith("\n1")


def test_page_chunking_never_crosses_pages(lab_env):
    pdf = lab_env / "data" / "pdfs" / "sample_manual.pdf"
    stream = build_stream(*parse_pdf(pdf, ParseConfig()))
    chunks = chunk_stream(stream, ChunkConfig(method="page", chunk_size=1000, chunk_overlap=0))
    assert chunks and all(len(c.pdf_pages) == 1 for c in chunks)
    small = chunk_stream(stream, ChunkConfig(method="page", chunk_size=40, chunk_overlap=0))
    assert len(small) > len(chunks)  # 긴 쪽은 쪽 안에서 다시 나뉜다


def test_config_round_trips_and_rejects_out_of_range_values():
    cfg = PipelineConfig.model_validate({"parse": {"parser": "pdfplumber"},
                                         "chunk": {"method": "page", "separators": ["\n", "。"]},
                                         "generation": {"temperature": None}})
    assert cfg.parse.op == "pdfplumber" and [s.op for s in cfg.chunking.levels[0].steps] == ["split_pages", "recursive"]
    again = PipelineConfig.from_yaml_str(cfg.to_yaml())
    assert again == cfg and again.config_hash() == cfg.config_hash()
    # 예전(v1) 값 검사도 그대로, v2 연산자 파라미터도 같은 기준으로 막는다
    for bad in ({"retrieval": {"top_k": 0}}, {"retrieval": {"bm25_b": 1.5}}, {"generation": {"temperature": 3}},
                {"context": {"top_k": 0}}, {"parse": {"parser": "ocr"}}, {"chunk": {"method": "sentence"}},
                {"chunk": {"chunk_size": 100, "chunk_overlap": 100}}, {"chunk": {"chunk_size": 6000}},
                {"version": 2, "parse": {"op": "ocr"}},
                {"version": 2, "post": [{"op": "expand_parent"}]},                      # 부모 계층이 없다
                {"version": 2, "retrieval": [{"name": "s", "retrievers": [{"op": "bm25", "params": {"b": 2}}]}]}):
        with pytest.raises(ValidationError):
            PipelineConfig.model_validate(bad)


def test_operator_schemas_expose_limits(lab_env):
    from app.api import web

    cat = web.operator_catalog()
    ops = {(o["slot"], o["name"]): o for o in cat["operators"]}
    bm25 = ops[("retrieve", "bm25")]["schema"]["properties"]
    assert bm25["b"]["minimum"] == 0 and bm25["b"]["maximum"] == 1
    assert ops[("chunk", "recursive")]["schema"]["properties"]["size"]["maximum"] == 20000
    assert {n for s, n in ops if s == "parse"} == {"pymupdf", "pdfplumber", "pymupdf4llm"}
    assert [x["key"] for x in cat["skeleton"]][:3] == ["parse", "chunking", "indexes"]


def test_vector_rows_map_back_to_chunks_and_source(lab_env, test_cfg):
    from app.api import web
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
    for m, c in zip(manifest, idx.chunks):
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
        assert idx.chunks[hit["vector_row"]].chunk_id == hit["chunk_id"]
        assert hit["char_start"] is not None and hit["char_end"] > hit["char_start"]

    assert web.index_vector(iv, row)["vector_row"] == row
    with pytest.raises(HTTPException) as out_of_range:
        web.index_vector(iv, len(chunks))
    assert out_of_range.value.status_code == 416
    listed = web.index_provenance(iv, [chunks[0]["chunk_id"], chunks[1]["chunk_id"]])
    assert [p["vector_row"] for p in listed] == [0, 1]
    with pytest.raises(HTTPException):
        web.index_provenance(iv, ["no-such-chunk"])


def test_page_api_and_chunk_lab_accept_parser_choice(lab_env):
    from app.api import web

    filename = web.documents()[0]
    page = web.document_page(filename, 2, parser="pdfplumber")
    assert page["page"].section_title == "용지 걸림"
    preview = web.preview_chunks(web.ChunkPreview(filename=filename, page=2, chunk=ChunkConfig(method="page"),
                                                  parse=ParseConfig(parser="pymupdf4llm")))
    assert preview["chunks"] and all(c.method == "page" for c in preview["chunks"])


def test_pdf_lab_executes_custom_registered_parser(lab_env, monkeypatch):
    from fastapi.testclient import TestClient
    from pydantic import BaseModel

    from app import operators
    from app.api.main import app

    class Params(BaseModel):
        marker: str

    def marked(path, params, context):
        document, pages = parse_pdf(path, ParseConfig())
        for page in pages:
            page.text = params.marker + page.text
        return document, pages

    registered = operators.Operator("parse", "test_marker", "테스트 파서", Params, marked)
    monkeypatch.setitem(operators._REGISTRY, ("parse", "test_marker"), registered)
    client = TestClient(app)
    body = {"filename": "sample_manual.pdf", "page": 2,
            "parse": {"op": "test_marker", "params": {"marker": "확인 "}}}
    preview = client.post("/api/labs/pdf", json={**body, "save": False})
    assert preview.is_success, preview.text
    assert preview.json()["page"]["text"].startswith("확인 ")
    assert "history_id" not in preview.json()
    saved = client.post("/api/labs/pdf", json=body)
    assert saved.is_success and saved.json()["history_id"]
