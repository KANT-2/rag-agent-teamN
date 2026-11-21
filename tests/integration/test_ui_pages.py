"""샘플 PDF와 임시 인덱스로 Streamlit 화면을 검증한다."""
import json
from pathlib import Path

import httpx
import pytest

from app.config import PipelineConfig
from app.pipeline.offline import build_index
from app.pipeline.presets import presets
from app.storage import db

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
pytest.importorskip("tabulate")

pytestmark = pytest.mark.integration
UI = Path(__file__).resolve().parents[2] / "app" / "ui"


@pytest.fixture(autouse=True)
def ui_env(lab_env, test_cfg, monkeypatch):
    monkeypatch.syspath_prepend(str(UI))  # streamlit run Home.py가 추가하는 경로
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("OPENAI_MODEL", "")
    monkeypatch.setenv("OPENAI_MODEL_B", "")
    config = next(preset["config"] for preset in presets(test_cfg) if preset["id"] == "parent_child")
    build_index(PipelineConfig.model_validate(config))
    return lab_env


def test_retrieval_lab_search():
    at = AppTest.from_file(str(UI / "pages" / "4_Retrieval_Lab.py"), default_timeout=300).run()
    at.main.text_input[0].set_value("MFC-B200DW 용지 걸림")
    at.main.button[0].click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert {"**Dense (cosine)**", "**BM25**", "**Hybrid RRF**"} <= {m.value for m in at.markdown}
    comparison = next(df.value for df in at.dataframe if "hybrid_rank" in df.value)
    assert comparison["hybrid_rank"].notna().any()


def test_playground_mock_run():
    at = AppTest.from_file(str(UI / "pages" / "5_RAG_Playground.py"), default_timeout=300).run()
    at.sidebar.selectbox[0].select("mock").run()
    next(field for field in at.main.text_area if field.label == "질문").set_value("MFC-B200DW 용지 걸림")
    at.main.button[0].click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert any("답변" in m.value and "[valid]" in m.value for m in at.markdown)


def test_artifacts_can_be_imported_searched_and_opened(ui_env):
    legacy_path = ui_env / "artifacts" / "runs" / "legacy_record.json"
    legacy_path.parent.mkdir()
    legacy_path.write_text('{"answer":"이전 실행 결과"}', encoding="utf-8")
    at = AppTest.from_file(str(UI / "pages" / "9_Artifacts.py")).run()
    next(w for w in at.main.button if w.label == "기존 파일 가져오기").click().run()
    next(w for w in at.main.text_input if w.label == "산출물 이름 또는 ID 검색").set_value("legacy").run()
    assert not at.exception, [e.message for e in at.exception]
    assert json.loads(at.json[0].value)["answer"] == "이전 실행 결과"
    assert legacy_path.exists()

    next(w for w in at.main.selectbox if w.label == "유형").select("indexes")
    next(w for w in at.main.text_input if w.label == "산출물 이름 또는 ID 검색").set_value("vectors.npy").run()
    assert not at.exception, [e.message for e in at.exception]
    assert len(at.dataframe) == 1


def test_openai_key_is_session_local_and_excluded_from_run_records(ui_env, monkeypatch):
    from app.config import OPENAI_API_BASE_URL

    key = "sk-private-browser-key"
    authorizations = []
    model_calls = []

    def list_models(url, *, headers, timeout):
        assert url == f"{OPENAI_API_BASE_URL}/models"
        model_calls.append(headers["Authorization"])
        return httpx.Response(200, json={"data": [{"id": "test-model"}]}, request=httpx.Request("GET", url))

    def reject_key(url, *, json, headers, timeout):
        assert url == f"{OPENAI_API_BASE_URL}/chat/completions"
        assert key not in str(json)
        authorizations.append(headers["Authorization"])
        return httpx.Response(401, json={"error": {"message": f"Invalid API key: {key}"}})

    monkeypatch.setattr(httpx, "post", reject_key)
    monkeypatch.setattr(httpx, "get", list_models)
    page = str(UI / "pages" / "5_RAG_Playground.py")
    at = AppTest.from_file(page).run()
    next(w for w in at.sidebar.text_input if w.label == "개인 API 키").set_value(key)
    next(w for w in at.sidebar.button if w.label == "세션에 저장").click().run()
    assert at.session_state["session_openai_key"] == key
    assert at.sidebar.text_input(key="openai_key_input").value == ""
    assert "session_openai_key" not in AppTest.from_file(page).run().session_state

    next(w for w in at.sidebar.selectbox if w.label == "LLM provider").select("openai").run()
    assert next(w for w in at.sidebar.selectbox if w.label == "OpenAI 모델").value == "test-model"
    at.main.button[0].click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert authorizations == [f"Bearer {key}"]
    assert model_calls == [f"Bearer {key}"]
    assert any("401" in error.value and key not in error.value for error in at.error)
    assert key not in str(db.query("SELECT * FROM runs"))
    assert key not in str(db.query("SELECT * FROM stage_traces"))
    assert not db.query("SELECT path FROM artifacts WHERE instr(payload, ?) > 0", (key.encode(),))

    next(w for w in at.sidebar.button if w.label == "저장한 키 지우기").click().run()
    assert "session_openai_key" not in at.session_state
    assert at.sidebar.text_input(key="openai_key_input").value == ""
