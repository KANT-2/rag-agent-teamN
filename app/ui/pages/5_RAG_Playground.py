"""Stage 8~10 — RAG Playground: 질문 → 전체 파이프라인 → 답변 + 인용 검증."""
from common import config_editor, index_picker, page_setup, results_df, session_model_catalog, session_openai_key  # noqa: I001

import pandas as pd
import streamlit as st

from app.config import PipelineConfig, get_settings
from app.pipeline.index_store import load_index
from app.pipeline.online import run_query
from app.pipeline.presets import apply_quick, bind_to_index
from app.storage.artifacts import read_jsonl

page_setup("💬 RAG Playground")
iv = index_picker()
if not iv:
    st.stop()
idx = load_index(iv)

s = get_settings()
session_key = session_openai_key()
has_openai_key = bool(session_key or s.openai_api_key)
with st.sidebar:
    st.subheader("생성 설정 (빠른 변경)")
    provider = st.selectbox("LLM provider", ["openai", "mock", None], index=2 if has_openai_key else 1,
                            format_func=lambda v: v or "YAML 설정 사용")
    model = ""
    if provider == "openai":
        catalog = session_model_catalog()
        model = st.selectbox("OpenAI 모델", [*catalog["options"], None], format_func=lambda value: value or "직접 입력")
        if model is None:
            model = st.text_input("모델명", "")
        if catalog["status"] != "ok":
            st.caption("OpenAI 목록을 불러올 수 없습니다. 키를 확인하거나 모델명을 직접 입력하세요.")
    mode = st.radio("모드", [None, "rag", "llm_only", "gold_context"], format_func=lambda v: v or "YAML 설정 사용",
                    help="gold_context 는 정답 페이지 입력 필요")
    method = st.selectbox("검색 방식", [None, "dense", "bm25", "hybrid"], format_func=lambda v: v or "YAML 설정 사용")
    rerank = st.selectbox("Re-ranking", [None, True, False],
                          format_func=lambda v: {None: "YAML 설정 사용", True: "사용", False: "사용 안 함"}[v])
    ctx_k = st.number_input("Context top_k", 1, 50, value=None, placeholder="YAML 설정 사용")

with st.expander("고급: 전체 설정 YAML"):
    cfg = config_editor("pg_cfg")
if cfg is None:
    st.stop()
try:
    cfg, notes = bind_to_index(cfg, idx.pipeline)
    cfg = apply_quick(cfg, method=method, rerank=rerank)
    data = cfg.model_dump()
    data["mode"] = mode or cfg.mode
    if provider == "openai":
        data["generation"] = {"op": "openai", "params": {**cfg.generation.params, "model": model}}
    elif provider == "mock" and cfg.generation.op != "mock":
        data["generation"] = {"op": "mock"}
    if ctx_k is not None:
        if cfg.context.op != "budget":
            raise ValueError("Context top_k는 예산 문맥 구성에서 쓸 수 있습니다.")
        data["context"]["params"]["top_k"] = int(ctx_k)
    cfg = PipelineConfig.model_validate(data)
except ValueError as exc:
    st.error(str(exc))
    st.stop()
for note in notes:
    st.info(note)
if cfg.generation.op == "openai" and not has_openai_key:
    st.warning("사이드바에서 OpenAI API 키를 저장하거나 mock provider를 선택하세요.")

question = st.text_area("질문", "MFC-L2800DW 에서 용지 걸림이 발생하면 어떻게 하나요?", height=80)
gold = None
if cfg.mode == "gold_context":
    c1, c2 = st.columns(2)
    gf = c1.selectbox("정답 문서", sorted({r["source_file"] for r in read_jsonl(f"indexes/{iv}/chunks.jsonl")}))
    gp = c2.text_input("정답 PDF 페이지 (쉼표)", "")
    gold = [(gf, int(p)) for p in gp.split(",") if p.strip().isdigit()]

if not st.button("실행", type="primary"):
    st.stop()
with st.spinner("파이프라인 실행 중…"):
    out = run_query(question, cfg, iv, st.session_state.get("user") or "anonymous",
                    gold_pages=gold, openai_api_key=session_key)

if out.get("error"):
    st.error(out["error"])
st.caption(f"run_id `{out['run_id']}` · trace_id `{out['trace_id']}` · 총 {out['total_ms']:.0f} ms · "
           f"config_hash `{out['config_hash']}`")

if "final_answer" in out:
    v = out["validation"]
    color = {"valid": "green", "insufficient_evidence": "orange"}.get(v["status"], "red")
    st.markdown(f"### 답변  :{color}[[{v['status']}]]")
    st.markdown(out["final_answer"])
    if v["notes"]:
        st.warning("; ".join(v["notes"]))
    g = out["generation"]
    c = st.columns(4)
    c[0].metric("입력 토큰", g["input_tokens"])
    c[1].metric("출력 토큰", g["output_tokens"])
    c[2].metric("LLM 지연(ms)", round(g["latency_ms"]))
    c[3].metric("비용(USD)", g["cost_usd"] if g["cost_usd"] is not None else "단가 미설정")

t1, t2, t3, t4, t5 = st.tabs(["단계별 시간", "검색 결과", "LLM 에 전달된 문맥", "전체 프롬프트", "인용 검증"])
with t1:
    st.bar_chart(pd.Series(out["stage_timings_ms"]).drop("rag_pipeline", errors="ignore"))
    st.json(out["stage_timings_ms"])
with t2:
    st.json(out.get("query", {}))
    if out.get("retrieval"):
        st.dataframe(results_df(out["retrieval"]), hide_index=True, use_container_width=True)
with t3:
    for i, c in enumerate(out.get("context", []), 1):
        with st.expander(f"[C{i}] {c['section_title']} · {c['source_file']} p{c['pdf_pages']} · {c['token_count']} tok"):
            st.caption(f"{c['chunk_id']} · 적용 모델: {', '.join(c['applicable_models'])}")
            st.text(c["text"])
    if out.get("excluded"):
        st.markdown("**제외된 청크**")
        st.dataframe(pd.DataFrame(out["excluded"]), hide_index=True)
with t4:
    for m in out.get("messages", []):
        st.markdown(f"**{m['role']}**")
        st.text(m["content"])
with t5:
    st.json(out.get("validation", {}))
    st.caption("규칙 기반 검증: 인용 라벨 존재 / 페이지 표기 일치 / 대상 모델 적용 여부. "
               "인용이 존재해도 내용이 근거에 의해 뒷받침되는지는 별도로 판단해야 합니다.")
