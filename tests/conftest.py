"""테스트 공통 픽스처.

- 모든 테스트는 임시 artifacts/DB 를 사용한다 (실제 실험 데이터에 영향 없음).
- sample_pdf: Brother 매뉴얼 구조(표지 모델 목록, breadcrumb, TOC, 페이지 라벨, 모델 블록)를 흉내 낸 작은 PDF.
- 실제 PDF/모델을 쓰는 통합 테스트는 tests/integration/ 에 있고 `-m integration` 으로만 실행된다.
"""
from __future__ import annotations

import json
import os

# 개발자의 .env(Google 로그인·API 키 등)를 읽지 않는다. app.config 를 import 하기 전에 정해야 한다.
os.environ["RAG_SKIP_DOTENV"] = "1"

import pymupdf  # noqa: E402
import pytest  # noqa: E402

PAGES = [
    # (breadcrumb or None, lines, printed label)
    (None, ["온라인 사용자 설명서", "MFC-A100DW", "MFC-B200DW"], "C1"),
    ("Home > 문제 해결 > 용지 걸림", ["용지 걸림", "용지가 걸린 경우 다음 절차를 따르십시오.",
                                     ">> MFC-A100DW", ">> MFC-B200DW",
                                     "MFC-A100DW", "1. 후면 커버를 엽니다.", "2. 걸린 용지를 천천히 당겨 빼냅니다.",
                                     "MFC-B200DW", "1. 스캐너 커버를 들어 올립니다.", "2. 드럼 장치를 꺼냅니다."], "1"),
    ("Home > 네트워크 > 무선 LAN 설정", ["무선 LAN 설정", "무선 네트워크 이름(SSID)과 네트워크 키를 확인하십시오.",
                                         "오류 코드 TS-05 가 표시되면 SSID 와 암호가 정확하지 않은 것입니다."], "2"),
    (None, ["무선 연결이 끊어지면 라우터를 다시 시작하십시오.", "(MFC-B200DW) 터치스크린에서 Wi-Fi 를 누릅니다."], "3"),
    ("Home > 소모품 > 토너 교체", ["토너 교체", "토너 부족 메시지가 나타나면 새 토너 카트리지를 준비하십시오."], "4"),
]
TOC = [[1, "온라인 사용자 설명서 MFC-A100DW/MFC-B200DW", 1], [2, "문제 해결", 2], [3, "용지 걸림", 2],
       [2, "네트워크", 3], [3, "무선 LAN 설정", 3], [2, "소모품", 5], [3, "토너 교체", 5]]


def make_sample_pdf(path) -> None:
    doc = pymupdf.open()
    for bc, lines, _ in PAGES:
        page = doc.new_page()
        y = 50
        if bc:
            page.insert_text((40, y), bc, fontname="korea", fontsize=8)
            y += 30
        for ln in lines:
            page.insert_text((50, y), ln, fontname="korea", fontsize=10)
            y += 30  # 줄 간격을 넓혀 각 줄이 별도 블록이 되도록
        page.insert_text((300, 800), _, fontname="korea", fontsize=8)
    doc.set_toc(TOC)
    doc.set_page_labels([{"startpage": 0, "prefix": "C", "style": "D", "firstpagenum": 1},
                         {"startpage": 1, "prefix": "", "style": "D", "firstpagenum": 1}])
    doc.save(path)


@pytest.fixture()
def set_env(monkeypatch):
    """환경변수를 바꾸고 설정 캐시를 비운다: set_env(OPENAI_MODEL="x", OPENAI_API_KEY=None)."""
    from app import config

    def apply(**values: str | None) -> None:
        for name, value in values.items():
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        config.get_settings.cache_clear()

    yield apply
    config.get_settings.cache_clear()


@pytest.fixture()
def lab_env(tmp_path, set_env):
    """임시 데이터/아티팩트 디렉터리 + 샘플 PDF."""
    from app.pipeline import index_store

    data = tmp_path / "data"
    (data / "pdfs").mkdir(parents=True)
    (data / "eval").mkdir()
    make_sample_pdf(data / "pdfs" / "sample_manual.pdf")
    set_env(RAG_DATA_DIR=str(data), RAG_ARTIFACT_DIR=str(tmp_path / "artifacts"),
            RAG_DB_PATH=str(tmp_path / "artifacts" / "lab.sqlite3"), QDRANT_URL=None)
    index_store.clear_caches()
    yield tmp_path
    index_store.clear_caches()


TEST_CONFIG = {
    "chunking": {"levels": [{"name": "chunk", "steps": [
        {"op": "split_sections"}, {"op": "split_model_blocks"},
        {"op": "recursive", "params": {"size": 200, "overlap": 20}}]}]},
    "indexes": [{"name": "chunk", "level": "chunk", "embedder": {"op": "hash", "params": {"dim": 64}}}],
    "retrieval": [{"name": "search", "retrievers": [{"op": "dense", "params": {"index": "chunk"}}], "top_k": 5}],
    "generation": {"op": "mock", "params": {"model": "mock"}},
}


@pytest.fixture()
def test_cfg():
    """외부 모델/API 없이 동작하는 설정 (hash 임베딩 + mock LLM)."""
    from app.config import PipelineConfig

    return PipelineConfig.model_validate(json.loads(json.dumps(TEST_CONFIG)))


@pytest.fixture()
def as_owner():
    """with as_owner("someone"): 그 안의 API 요청은 그 사람이 보낸 것으로 본다."""
    from contextlib import contextmanager

    from app.api.auth import current_owner
    from app.api.main import app

    @contextmanager
    def acting(owner: str):
        app.dependency_overrides[current_owner] = lambda: owner
        try:
            yield
        finally:
            app.dependency_overrides.pop(current_owner, None)

    return acting


def write_dataset(lab_env, cases: list[dict], name: str = "smoke") -> None:
    """data/eval/<name>.jsonl 에 평가 문항을 쓴다."""
    rows = [{"gold_source_file": "sample_manual.pdf", "origin": "smoke", **case} for case in cases]
    (lab_env / "data" / "eval" / f"{name}.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8")


def set_chunk(cfg, **params):
    """테스트용: 한 계층 설정의 마지막 크기 분할 단계 값을 바꾼다 (size, overlap 등)."""
    cfg.chunking.levels[0].steps[-1].params.update(params)
    return cfg


def set_method(cfg, method, rerank=None):
    from app.pipeline.presets import apply_quick
    return apply_quick(cfg, method=method, rerank=rerank)


def kst_day(created_at: str) -> tuple[str, str]:
    """created_at 이 든 한국 시간(+09:00) 하루의 [시작, 끝) — 생성 기간 필터 검사용."""
    from datetime import datetime, timedelta, timezone

    kst = timezone(timedelta(hours=9))
    start = datetime.fromisoformat(created_at).astimezone(kst).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.isoformat(), (start + timedelta(days=1)).isoformat()


def save_version(client, stage: str, **payload) -> dict:
    """데이터 버전 작업을 큐에 넣고 Worker 로 실행해, 저장된 버전의 참조 {stage, kind, record_id} 를 돌려준다."""
    from app.workers.worker import run_next_job

    reply = client.post(f"/api/data/versions/{stage}", json=payload)
    assert reply.status_code == 202, reply.text
    assert run_next_job()
    job = client.get(f"/api/data/versions/jobs/{reply.json()['job_id']}").json()
    assert job["status"] == "done", job
    return job["result"]
