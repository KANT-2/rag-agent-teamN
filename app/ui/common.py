"""Streamlit 공통 유틸 (UI 전용 — RAG 로직은 여기에 두지 않는다)."""
from __future__ import annotations

import hashlib
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
import yaml  # noqa: E402

from app.config import PipelineConfig, get_settings  # noqa: E402
from app.core.generation.providers import openai_model_catalog  # noqa: E402
from app.pipeline.index_store import list_indexes  # noqa: E402


def session_openai_key() -> str | None:
    return st.session_state.get("session_openai_key")


def session_model_catalog() -> dict:
    key = session_openai_key()
    settings = get_settings()
    fingerprint = hashlib.sha256((key or settings.openai_api_key or "").encode()).digest()
    cached = st.session_state.get("openai_model_catalog")
    if cached and cached[0] == fingerprint and cached[1] > time.monotonic():
        return cached[2]
    data = openai_model_catalog(openai_api_key=key)
    st.session_state["openai_model_catalog"] = (fingerprint, time.monotonic() + (60 if data["status"] == "ok" else 5), data)
    return data


def _save_openai_key() -> None:
    key = st.session_state["openai_key_input"].strip()
    st.session_state["openai_key_input"] = ""
    if key and key.isascii() and key.isprintable() and not any(c.isspace() for c in key):
        st.session_state["session_openai_key"] = key
    else:
        st.session_state["openai_key_input_error"] = True


def _clear_openai_key() -> None:
    st.session_state.pop("session_openai_key", None)
    st.session_state["openai_key_input"] = ""


def _openai_key_settings() -> None:
    with st.expander("OpenAI API 키"):
        st.caption("브라우저 세션 동안 저장됩니다. 개인 키는 OpenAI 공식 API에 사용됩니다.")
        with st.form("openai_key_form"):
            st.text_input("개인 API 키", type="password", autocomplete="off", key="openai_key_input")
            st.form_submit_button("세션에 저장", on_click=_save_openai_key)
        if st.session_state.pop("openai_key_input_error", False):
            st.error("공백 없이 API 키를 입력하세요.")
        if session_openai_key():
            st.caption("개인 API 키 사용 중")
            st.button("저장한 키 지우기", on_click=_clear_openai_key)


def page_setup(title: str) -> str:
    """로컬 페이지 공통 설정을 적용하고 사용자 이름을 반환한다."""
    st.set_page_config(page_title=f"{title} · RAG Lab", layout="wide")
    with st.sidebar:
        user = st.text_input("내 이름 (실험 담당자 기록용)", key="user", value=st.session_state.get("user", ""))
        _openai_key_settings()
    st.title(title)
    return user or "anonymous"


def default_config() -> PipelineConfig:
    p = ROOT / "configs" / "baseline.yaml"
    return PipelineConfig.from_yaml(p) if p.exists() else PipelineConfig()


def index_structure(row: dict) -> tuple[str, str]:
    pipeline = row["pipeline"]
    if pipeline is None:
        return "–", "–"
    levels = ", ".join(level["name"] for level in pipeline["chunking"]["levels"])
    embedders = []
    for index in pipeline["indexes"]:
        step = index.get("embedder")
        if step:
            embedders.append(step["params"].get("model") or step["op"])
    return levels, ", ".join(dict.fromkeys(embedders)) or "BM25"


def index_picker(key: str = "index", label: str = "인덱스 버전") -> str | None:
    rows = list_indexes()
    if not rows:
        st.warning("준비된 인덱스가 없습니다. Experiments 페이지에서 인덱스를 빌드하거나 "
                   "`python -m scripts.build_index` 를 실행하세요.")
        return None
    opts = {}
    for row in rows:
        version = row["index_version"]
        levels, embedders = index_structure(row)
        opts[version] = f"{version} · {levels} · {embedders} · {row['chunk_count']}개 청크"
    return st.selectbox(label, list(opts), format_func=opts.get, key=key)


def config_editor(key: str, base: PipelineConfig | None = None) -> PipelineConfig | None:
    """YAML 로 전체 설정을 편집. 잘못된 값이면 오류 표시 후 None."""
    base = base or default_config()
    text = st.text_area("파이프라인 설정 (YAML)", value=base.to_yaml(), height=420, key=key)
    try:
        cfg = PipelineConfig.model_validate(yaml.safe_load(text) or {})
        st.caption(f"config_hash = `{cfg.config_hash()}`")
        return cfg
    except Exception as e:
        st.error(f"설정 오류: {e}")
        return None


def results_df(results: list[dict], extra: tuple[str, ...] = ()) -> pd.DataFrame:
    rows = []
    for r in results:
        row = {"rank": r["rank"], "score": round(r["score"], 5), "pdf_pages": r["pdf_pages"],
               "printed": r.get("printed_pages"), "section": r["section_title"],
               "models": ", ".join(r["applicable_models"][:4]) + (" …" if len(r["applicable_models"]) > 4 else ""),
               "scope": r.get("model_scope_basis"), "chunk_id": r["chunk_id"]}
        for e in extra:
            row[e] = r.get("details", {}).get(e)
        rows.append(row)
    return pd.DataFrame(rows)
