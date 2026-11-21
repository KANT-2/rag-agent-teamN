"""Trace Explorer — Run/Trace 를 선택해 단계별 입력·출력·설정·시간·오류를 확인."""
from common import page_setup  # noqa: I001

import pandas as pd
import streamlit as st

from app.observability.tracer import load_trace
from app.storage import db
from app.storage.artifacts import read_json

page_setup("🧵 Trace Explorer")

runs = db.query("SELECT run_id, trace_id, question, created_by, status, total_ms, created_at, experiment_id"
                " FROM runs ORDER BY created_at DESC LIMIT 200")
offline = db.query("SELECT index_version, trace_id, created_at, status FROM index_versions ORDER BY created_at DESC")
adhoc = db.query("SELECT trace_id, MIN(start_time) t, COUNT(*) n FROM stage_traces WHERE run_id IS NULL AND"
                 " stage_type='online' GROUP BY trace_id ORDER BY t DESC LIMIT 50")

src = st.radio("대상", ["질문 실행 (Run)", "인덱스 빌드 (Offline)", "Retrieval Lab 검색", "trace_id 직접 입력"], horizontal=True)
trace_id = None
if src.startswith("질문"):
    if runs:
        opts = {r["trace_id"]: f"{r['created_at'][:19]} · {r['status']} · {r['created_by']} · {(r['question'] or '')[:50]}"
                for r in runs}
        trace_id = st.selectbox("Run", list(opts), format_func=opts.get)
elif src.startswith("인덱스"):
    if offline:
        opts = {r["trace_id"]: f"{r['index_version']} · {r['status']} · {r['created_at'][:19]}" for r in offline}
        trace_id = st.selectbox("Index build", list(opts), format_func=opts.get)
elif src.startswith("Retrieval"):
    if adhoc:
        opts = {r["trace_id"]: f"{r['t'][:19]} · {r['n']} stages" for r in adhoc}
        trace_id = st.selectbox("Trace", list(opts), format_func=opts.get)
else:
    trace_id = st.text_input("trace_id")
if not trace_id:
    st.stop()

stages = load_trace(trace_id)
if not stages:
    st.warning("기록이 없습니다")
    st.stop()

df = pd.DataFrame([{"seq": s["seq"], "stage": s["stage_name"], "status": s["status"],
                    "duration_ms": round(s["duration_ms"] or 0, 1), "start": s["start_time"][11:23],
                    "parent": s["parent_stage_id"]} for s in stages])
parents = {stage["parent_stage_id"] for stage in stages if stage["parent_stage_id"]}
is_total = [stage["stage_name"] in {"rag_pipeline", "build_index", "workbench_step"}
            or (stage["stage_id"] in parents and not stage["parent_stage_id"] and not stage.get("operator"))
            for stage in stages]
leaf = df.loc[[not total for total in is_total]]
c1, c2 = st.columns([1, 1])
c1.dataframe(df, hide_index=True, use_container_width=True)
if not leaf.empty:
    slowest = leaf.sort_values("duration_ms", ascending=False).iloc[0]
    c2.metric("가장 오래 걸린 단계", slowest["stage"], f"{slowest['duration_ms']} ms")
    c2.bar_chart(leaf.set_index("stage")["duration_ms"])


def show_ref(label: str, ref):
    if not ref:
        return
    if isinstance(ref, dict) and "artifact" in ref:
        st.caption(f"{label}: artifact `{ref['artifact']}` ({ref.get('bytes', 0):,} bytes)")
        if ref.get("summary"):
            st.json(ref["summary"])
        if st.checkbox(f"{label} 전체 열기", key=f"{label}{id(ref)}"):
            st.json(read_json(ref["artifact"]), expanded=False)
    else:
        st.caption(label)
        st.json(ref, expanded=False)


for s in stages:
    icon = {"ok": "✅", "error": "❌", "running": "⏳"}[s["status"]]
    with st.expander(f"{icon} {s['seq']:02d}. {s['stage_name']} — {round(s['duration_ms'] or 0, 1)} ms"):
        st.caption(f"stage_id `{s['stage_id']}` · parent `{s['parent_stage_id']}` · {s['start_time']} → {s['end_time']}")
        if s["error_message"]:
            st.error(s["error_message"])
        show_ref("Input", s["input_reference"])
        show_ref("Output", s["output_reference"])
        if s["config_snapshot"]:
            st.caption("Configuration")
            st.json(s["config_snapshot"], expanded=False)
        if s["artifacts"]:
            st.caption(f"Artifacts: {s['artifacts']}")
