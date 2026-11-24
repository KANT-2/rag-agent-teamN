"""외부 PDF 분석 입력의 출처 연결과 구조 청킹의 실제 정보 보존을 검증한다."""
import json

import pymupdf
import pytest
from pydantic import ValidationError

from app import operators
from app.config import ChunkingSpec, PipelineConfig
from app.core.chunking.stream import build_stream
from app.core.parsing.pymupdf_parser import parse_pdf
from app.operators.chunk_ops import ChunkContext, Span
from app.operators.structured_chunk_ops import ManualChunkParams, manual_chunks
from app.operators.structured_parse_ops import LayoutParams, ManualParseParams, layout, manual_parse
from app.pipeline.chunk_levels import build_levels
from app.pipeline.index_store import load_index
from app.pipeline.offline import build_index
from app.pipeline.online import run_query


def encoded(pages):
    return json.dumps({"pages": pages}, ensure_ascii=False)


def imported(lab_env, pages):
    return manual_parse(lab_env / "data/pdfs/sample_manual.pdf", ManualParseParams(content=encoded(pages)))


def blocks_page(number=2):
    return {"source_file": "sample_manual.pdf", "pdf_page": number, "blocks": [
        {"kind": "table_row", "text": "종류: 대용량 토너\n예상 출력량: 약 3,000페이지",
         "applicable_models": ["MFC-A100DW"], "conditions": ["한국", "A4 단면"]},
        {"kind": "procedure", "text": "1. 덮개를 엽니다.\n2. 새 토너를 넣습니다.",
         "applicable_models": ["MFC-B200DW"]},
    ]}


def chunks(stream, *steps):
    spec = ChunkingSpec.model_validate({"levels": [{"steps": list(steps)}]})
    for step in spec.levels[0].steps:
        step.params = operators.normalize_params("chunk", step.op, step.params)
    return build_levels(stream, spec)


def test_manual_parse_preserves_original_and_structured_scope(lab_env):
    path = lab_env / "data/pdfs/sample_manual.pdf"
    _, original = parse_pdf(path)
    document, pages = imported(lab_env, [blocks_page()])
    assert pages[1].raw_text == original[1].raw_text
    assert pages[1].printed_page == "1" and pages[1].pdf_page == 2
    assert pages[2].model_dump(exclude={"parse_ms"}) == original[2].model_dump(exclude={"parse_ms"})
    stream = build_stream(document, pages)
    result = chunks(stream, {"op": "structured", "params": {"size": 10}})
    table = next(c for c in result if "3,000" in c.text)
    assert table.applicable_models == ["MFC-A100DW"]
    assert table.conditions == ["한국", "A4 단면"] and table.pdf_pages == [2]
    assert table.content_types == ["table_row"] and "적용 조건: 한국; A4 단면" in table.text
    procedure = next(c for c in result if "새 토너" in c.text)
    assert "1. 덮개" in procedure.text and procedure.applicable_models == ["MFC-B200DW"]
    assert len(procedure.text) > 10  # 의미 단위 보존을 선택하면 목표 크기를 넘을 수 있다.


def test_manual_parse_validates_pages_and_json(lab_env):
    duplicate = blocks_page()
    with pytest.raises(ValidationError, match="중복"):
        ManualParseParams(content=encoded([duplicate, duplicate]))
    with pytest.raises(ValidationError):
        ManualParseParams(content='{"pages": [')
    with pytest.raises(ValueError, match="1~5"):
        imported(lab_env, [blocks_page(6)])
    with pytest.raises(ValueError, match="source_file"):
        imported(lab_env, [{**blocks_page(), "source_file": "wrong.pdf"}])
    with pytest.raises(ValueError, match="분석 결과가 없습니다"):
        manual_parse(lab_env / "data/pdfs/sample_manual.pdf",
                     ManualParseParams(content=encoded([blocks_page()]), missing_pages="error"))


def test_scoped_merge_keeps_model_and_page_boundaries(lab_env):
    document, pages = imported(lab_env, [blocks_page()])
    stream = build_stream(document, pages)
    result = chunks(stream, {"op": "structured", "params": {"size": 900}},
                    {"op": "merge_scoped", "params": {"min_size": 2000, "protect_blocks": False}})
    assert not any("3,000" in c.text and "새 토너" in c.text for c in result)
    # 동일 섹션이 이어지는 PDF 3~4쪽도 페이지 보호를 켜면 합치지 않는다.
    legacy = build_stream(*parse_pdf(lab_env / "data/pdfs/sample_manual.pdf"))
    result = chunks(legacy, {"op": "split_pages"}, {"op": "merge_scoped", "params": {"min_size": 2000}})
    assert all(len(c.pdf_pages) == 1 for c in result)


def test_manual_chunks_locate_exact_text_and_reject_ambiguous_or_outside_parent(lab_env):
    document, pages = imported(lab_env, [{"source_file": "sample_manual.pdf", "pdf_page": 2,
                                        "text": "같은 설명입니다.\n같은 설명입니다.\n다른 설명입니다."}])
    stream = build_stream(document, pages)
    context = ChunkContext(stream)
    spans = [Span(0, len(stream.text))]
    entry = {"source_file": "sample_manual.pdf", "pdf_page": 2, "text": "같은 설명입니다."}
    def params(**updates):
        return ManualChunkParams(content=json.dumps({"chunks": [{**entry, **updates}]}), keep_remaining=False)
    with pytest.raises(ValueError, match="occurrence"):
        manual_chunks(spans, params(), context)
    chosen, = manual_chunks(spans, params(occurrence=2), context)
    assert stream.text[chosen.start:chosen.end] == entry["text"]
    assert chosen.start > stream.page_starts[2]
    with pytest.raises(ValueError, match="찾지 못"):
        manual_chunks(spans, params(text="존재하지 않는 본문"), context)
    with pytest.raises(ValueError, match="부모 범위"):
        manual_chunks([Span(0, chosen.start)], params(occurrence=2), context)
    selected = manual_chunks(spans, ManualChunkParams(content=json.dumps({"chunks": [{**entry, "occurrence": 1}]})), context)
    assert "다른 설명입니다." in "".join(stream.text[s.start:s.end] for s in selected)


def test_layout_table_rows_keep_headers_values_and_model_scope(lab_env):
    path = lab_env / "data/pdfs/table.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 40), "Supplies")
        for x in (40, 190, 340):
            page.draw_line((x, 70), (x, 160))
        for y in (70, 100, 130, 160):
            page.draw_line((40, y), (340, y))
        for x, y, value in ((50, 90, "Model"), (200, 90, "Yield"), (50, 120, "MFC-A100DW"),
                            (200, 120, "3000"), (50, 150, "MFC-B200DW"), (200, 150, "5000")):
            page.insert_text((x, y), value)
        page.insert_text((40, 200), "1. Open the cover.")
        page.insert_text((40, 230), "2. Replace the toner.")
        pdf.set_toc([[1, "Manual", 1], [2, "Supplies", 1]])
        pdf.save(path)
    document, pages = layout(path, LayoutParams())
    rows = [block for block in pages[0].blocks if block.kind == "table_row"]
    assert len(rows) == 2
    assert "Model: MFC-A100DW" in rows[0].text and "Yield: 3000" in rows[0].text
    assert rows[0].applicable_models == ["MFC-A100DW"]
    assert rows[1].applicable_models == ["MFC-B200DW"]
    assert pages[0].text.count("3000") == 1
    procedure, = [block for block in pages[0].blocks if block.kind == "procedure"]
    assert "1. Open" in procedure.text and "2. Replace" in procedure.text


def test_manual_analysis_reaches_index_and_answer_without_external_calls(lab_env, test_cfg):
    config = test_cfg.model_dump()
    config["parse"] = {"op": "manual", "params": {"content": encoded([blocks_page()]),
                                                    "extract_images": False, "extract_links": False}}
    config["chunking"] = {"levels": [{"steps": [{"op": "structured"}]}]}
    cfg = PipelineConfig.model_validate(config)
    version = build_index(cfg)
    indexed = load_index(version.index_version)
    assert any("3,000" in c.text and c.conditions == ["한국", "A4 단면"] for c in indexed.units)
    output = run_query("MFC-A100DW 토너 출력량", cfg, version.index_version, "test")
    assert not output.get("error"), output.get("error")
    assert any("3,000" in c["text"] for c in output["context"])


def test_new_ingestion_operators_are_schema_discoverable():
    catalog = {(entry["slot"], entry["name"]): entry for entry in operators.catalog()}
    for key in (("parse", "layout"), ("parse", "manual"), ("chunk", "structured"),
                ("chunk", "merge_scoped"), ("chunk", "manual")):
        assert key in catalog
    assert catalog["parse", "manual"]["schema"]["properties"]["content"]["x-widget"] == "json"


def test_external_analysis_survives_version_queue_and_reload(lab_env):
    from fastapi.testclient import TestClient
    from app.api.main import app
    from tests.conftest import save_version

    client = TestClient(app)
    parse = save_version(client, "pdf", filename="sample_manual.pdf", parse={
        "op": "manual", "params": {"content": encoded([blocks_page()]), "extract_images": False}})
    chunk = save_version(client, "chunking", source=parse, chunking={
        "levels": [{"steps": [{"op": "structured"}]}]})
    result = client.get("/api/data/versions/chunking/result", params={
        "kind": chunk["kind"], "record_id": chunk["record_id"], "limit": 100})
    assert result.is_success, result.text
    table = next(row for row in result.json()["rows"] if "3,000" in row["text"])
    assert table["conditions"] == ["한국", "A4 단면"]
    assert table["applicable_models"] == ["MFC-A100DW"] and table["pdf_pages"] == [2]
