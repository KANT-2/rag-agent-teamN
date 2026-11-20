"""Experiment Runner — 실험 생성/복제/실행, 인덱스 빌드, 작업 상태."""
from common import config_editor, default_config, page_setup  # noqa: I001

import pandas as pd
import streamlit as st

from app.config import PipelineConfig
from app.evaluation.dataset import list_datasets
from app.experiments.runner import create_experiment, diff_config, get_experiment, list_experiments
from app.workers.worker import enqueue, list_jobs

user = page_setup("🧪 Experiments")
st.markdown("실험 설정은 **실행 후 변경할 수 없습니다**. 기존 실험을 복제하고 설정 하나만 바꿔 새 실험을 만드세요. "
            "긴 작업은 Worker 가 처리하므로 이 화면을 닫아도 계속 진행됩니다.")

tab_new, tab_list, tab_jobs, tab_index = st.tabs(["새 실험 / 복제", "실험 목록", "작업 상태", "인덱스 빌드"])

with tab_new:
    exps = list_experiments()
    parent_id = st.selectbox("복제할 실험 (선택)", [None] + [e["experiment_id"] for e in exps],
                             format_func=lambda x: "— 새로 만들기 (baseline.yaml) —" if x is None else
                             f"{x} · {next(e['name'] for e in exps if e['experiment_id'] == x)}")
    base = PipelineConfig.from_yaml_str(get_experiment(parent_id)["config_yaml"]) if parent_id else default_config()
    datasets = list_datasets()
    c1, c2 = st.columns(2)
    with c1:
        name = st.text_input("실험 이름", f"{base.name}-copy" if parent_id else "baseline")
        dataset = st.selectbox("평가 데이터셋", datasets) if datasets else None
        purpose = st.text_area("실험 목적", height=70)
        hypothesis = st.text_area("개선 가설", height=70)
        repeats = st.number_input("반복 횟수 (LLM 비결정성 확인)", 1, 5, 1)
        generate = st.checkbox("LLM 답변 생성 (끄면 검색 지표만 — API 비용 0)", False)
    with c2:
        cfg = config_editor(f"exp_cfg_{parent_id}", base)
    if cfg is not None and parent_id:
        changed = diff_config(base.model_dump(), cfg.model_dump())
        st.markdown(f"**원본 대비 변경: {len(changed)}개**")
        st.json(changed)
        if len(changed) > 1:
            st.warning("두 개 이상의 변수를 바꾸면 성능 변화의 원인을 분리하기 어렵습니다.")
    if not user or user == "anonymous":
        st.info("사이드바에 이름을 입력하면 담당자로 기록됩니다.")
    if st.button("실험 생성 & 실행 대기열에 추가", type="primary", disabled=cfg is None or not dataset):
        cfg.name = name
        exp_id = create_experiment(name, user, cfg, dataset, purpose, hypothesis, parent_id, int(repeats), generate)
        job = enqueue("run_experiment", {"experiment_id": exp_id}, user)
        st.success(f"생성: {exp_id} · job {job}. Worker 가 실행합니다 (작업 상태 탭).")

with tab_list:
    exps = list_experiments()
    if exps:
        st.dataframe(pd.DataFrame([{"experiment_id": e["experiment_id"], "name": e["name"], "owner": e["owner"],
                                    "status": e["status"], "dataset": e["dataset_name"], "index": e["index_version"],
                                    "changed": e["changed_fields"], "config_hash": e["pipeline_config_hash"],
                                    "error": e["error"], "created_at": e["created_at"]} for e in exps]),
                     hide_index=True, use_container_width=True)
        pick = st.selectbox("설정 보기", [e["experiment_id"] for e in exps])
        st.code(get_experiment(pick)["config_yaml"], language="yaml")

with tab_jobs:
    if st.button("새로고침"):
        st.rerun()
    jobs = list_jobs(50)
    if jobs:
        st.dataframe(pd.DataFrame([{k: j[k] for k in ("job_id", "kind", "status", "created_by", "progress",
                                                      "created_at", "started_at", "finished_at")} for j in jobs]),
                     hide_index=True, use_container_width=True)
        failed = [j for j in jobs if j["status"] == "failed"]
        for j in failed[:5]:
            with st.expander(f"❌ {j['job_id']} 오류"):
                st.code(j["error"])

with tab_index:
    st.markdown("parse/chunk/embed 설정이 바뀌면 새 인덱스 버전이 생성됩니다 (기존 인덱스는 유지). "
                "전체 PDF 임베딩은 CPU 에서 수 분 걸립니다 — **버튼을 눌렀을 때만** 실행됩니다.")
    icfg = config_editor("idx_cfg")
    if st.button("인덱스 빌드 대기열에 추가", disabled=icfg is None):
        st.success(f"job {enqueue('build_index', {'config_yaml': icfg.to_yaml()}, user)}")
