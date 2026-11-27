"""직접 입력(manual) 원문은 input_blobs 에 한 번만 저장되고, 설정이 복사되는 곳에는 참조만 남는다."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import text


MARKER = "원문표지-7c1e"


def _content(marker: str = MARKER, pages=(1, 2)) -> str:
    body = f"{marker} 외부 분석 본문 " * 200
    return json.dumps({"pages": [{"source_file": "sample_manual.pdf", "pdf_page": page, "text": f"{page}쪽 {body}"}
                                 for page in pages]}, ensure_ascii=False)


def _ref(content: str) -> dict:
    return {"sha256": hashlib.sha256(content.encode()).hexdigest(), "chars": len(content)}


def _places_with(raw: str) -> set[str]:
    """DB 의 모든 텍스트·바이트 열에서 원문 JSON 이 (그대로 또는 JSON 문자열 안에 이스케이프되어) 든 '테이블.열'.
    파싱 결과 본문에는 원문의 text 가 들어가므로 표지 문자열이 아니라 원문 JSON 자체의 앞부분으로 찾는다."""
    from app.storage import db

    fragment = raw[:120]
    patterns = (fragment, json.dumps(fragment, ensure_ascii=False)[1:-1])
    found = set()
    with db.session() as current:
        connection = current.connection()
        tables = [row[0] for row in connection.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))]
        for table in tables:
            for column in [row[1] for row in connection.execute(text(f'PRAGMA table_info("{table}")'))]:
                hit = connection.execute(text(f'SELECT 1 FROM "{table}" WHERE instr(CAST("{column}" AS TEXT), :a) > 0 '
                                              f'OR instr(CAST("{column}" AS TEXT), :b) > 0 LIMIT 1'),
                                         {"a": patterns[0], "b": patterns[1]}).first()
                if hit:
                    found.add(f"{table}.{column}")
    return found


def test_blob_is_stored_once_and_written_from_read_or_write_sessions(lab_env):
    from app.storage import db, input_blobs

    first = input_blobs.put("가" * 10)
    assert first == input_blobs.put("가" * 10) == _ref("가" * 10)
    assert input_blobs.get(first) == "가" * 10
    with db.session():  # 저장된 설정을 읽는 도중에 원문이 들어와도 읽기 트랜잭션을 승격하지 않는다
        inside_read = input_blobs.put("나")
    with db.transaction():
        inside_write = input_blobs.put("다")
    assert input_blobs.get(inside_read) == "나" and input_blobs.get(inside_write) == "다"
    assert db.scalar(text("SELECT count(*) FROM input_blobs")) == 3


def test_manual_input_is_stored_once_across_every_saved_config(lab_env, test_cfg):
    from app.config import PipelineConfig
    from app.pipeline.offline import build_index

    content = _content()
    parse = {"op": "manual", "params": {"content": content, "extract_images": False}}
    chunk_content = json.dumps({"chunks": [{"source_file": "sample_manual.pdf", "pdf_page": 2,
                                            "text": f"2쪽 {MARKER} 외부 분석 본문"}]}, ensure_ascii=False)
    cfg = PipelineConfig.model_validate({**test_cfg.model_dump(), "parse": parse})
    assert cfg.parse.params["content_ref"] == _ref(content) and "content" not in cfg.parse.params
    build_index(cfg)
    chunked = PipelineConfig.model_validate({**test_cfg.model_dump(), "parse": parse, "chunking": {"levels": [
        {"name": "chunk", "steps": [{"op": "manual", "params": {"content": chunk_content, "keep_remaining": True}}]}]}})
    build_index(chunked)

    assert _places_with(content) == _places_with(chunk_content) == {"input_blobs.text"}
