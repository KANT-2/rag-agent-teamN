"""Dashboard (Streamlit 진입점).   streamlit run app/ui/Home.py"""
from common import index_structure, page_setup  # noqa: I001  (sys.path 설정 포함)

import pandas as pd
import streamlit as st

from app.config import get_settings
from app.experiments.runner import list_experiments
from app.pipeline.index_store import list_indexes
from app.pipeline.offline import list_pdfs
from app.storage import db
from app.workers.worker import list_jobs

page_setup("Brother RAG Research Lab")
st.caption("Understand → Implement → Observe → Experiment → Evaluate → Improve")

s = get_settings()
c1, c2, c3, c4 = st.columns(4)
c1.metric("PDF 문서", len(list_pdfs()))
c2.metric("인덱스 버전", len(list_indexes(status=None)))
c3.metric("실험", len(list_experiments()))
c4.metric("질문 실행(Run)", db.query("SELECT COUNT(*) n FROM runs")[0]["n"])

st.subheader("환경")
st.write({
    "Qdrant": s.qdrant_url or "embedded (artifacts/qdrant_local)",
    "OpenAI API 키": "설정됨" if s.openai_api_key else "없음 (Mock provider 만 사용 가능)",
    "OPENAI_MODEL": __import__("os").getenv("OPENAI_MODEL") or "(미설정)",
    "OPENAI_MODEL_B": __import__("os").getenv("OPENAI_MODEL_B") or "(미설정)",
    "대상 모델(TARGET_MODELS)": s.target_models or "(미설정 — 발제문 기준으로 .env 에 입력)",
})

st.subheader("인덱스")
idx = list_indexes(status=None)
if idx:
    records = []
    for row in idx:
        levels, embedders = index_structure(row)
        records.append({**{key: row[key] for key in ("index_version", "status", "created_by", "chunk_count",
                                                    "embedding_dim", "created_at", "trace_id")},
                        "levels": levels, "embed": embedders})
    st.dataframe(pd.DataFrame(records), hide_index=True, use_container_width=True)

st.subheader("최근 실험")
exps = list_experiments()[:20]
if exps:
    st.dataframe(pd.DataFrame([{"experiment_id": e["experiment_id"], "name": e["name"], "owner": e["owner"],
                                "status": e["status"], "dataset": e["dataset_name"],
                                **{k: (e["summary"] or {}).get(k) for k in ("hit@5", "mrr@5", "citation_valid_rate",
                                                                             "answer_accuracy", "latency_p95_ms")}}
                               for e in exps]), hide_index=True, use_container_width=True)
else:
    st.info("아직 실험이 없습니다.")

st.subheader("작업 큐")
jobs = list_jobs(10)
if jobs:
    st.dataframe(pd.DataFrame([{k: j[k] for k in ("job_id", "kind", "status", "created_by", "progress", "created_at")}
                               for j in jobs]), hide_index=True, use_container_width=True)
