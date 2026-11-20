"""Experiment Comparison & Report — 실험 간 지표 비교, 질문별 개선/악화, Markdown/CSV 내보내기."""
from common import page_setup  # noqa: I001

import pandas as pd
import streamlit as st

from app.experiments.runner import experiment_results, list_experiments, set_answer_judgement

page_setup("📊 Comparison & Report")
exps = [e for e in list_experiments() if e["status"] == "done"]
if not exps:
    st.info("완료된 실험이 없습니다")
    st.stop()
label = {e["experiment_id"]: f"{e['name']} · {e['owner']} · {e['experiment_id'][-8:]}" for e in exps}
picked = st.multiselect("비교할 실험 (첫 번째 = 기준)", list(label), format_func=label.get, default=list(label)[:2][::-1])
if not picked:
    st.stop()
by_id = {e["experiment_id"]: e for e in exps}

METRICS = ["hit@1", "hit@3", "hit@5", "hit@10", "recall@5", "mrr@5", "mrr@10", "ndcg@5", "answer_accuracy",
           "n_answers_judged", "citation_valid_rate", "unsupported_answer_rate", "latency_avg_ms", "latency_p50_ms",
           "latency_p95_ms", "input_tokens_avg", "output_tokens_avg", "cost_avg_usd", "n_retrieval_scored", "repeats"]
summary = pd.DataFrame({label[i]: {m: (by_id[i]["summary"] or {}).get(m) for m in METRICS} for i in picked})
st.subheader("평균 지표")
st.dataframe(summary, use_container_width=True)
st.caption("⚠️ 문항 수가 적으면(예: 공개 10문항) 1문항 차이가 10%p 입니다. 일반적 성능 향상으로 과장하지 마세요.")

st.subheader("질문별 비교 (첫 정답 순위)")
res = {i: experiment_results(i) for i in picked}
rows: dict[str, dict] = {}
for i in picked:
    for r in res[i]:
        if r.get("repeat", 0) != 0:
            continue
        row = rows.setdefault(r["question_id"], {"question_id": r["question_id"], "question": r["question"][:60]})
        row[f"rank · {label[i][:20]}"] = r["first_gold_rank"]
per_q = pd.DataFrame(rows.values())
if len(picked) >= 2 and not per_q.empty:
    a, b = [c for c in per_q.columns if c.startswith("rank")][:2]
    big = 999

    def verdict(x):
        ra, rb = x[a] if pd.notna(x[a]) else big, x[b] if pd.notna(x[b]) else big
        return "개선" if rb < ra else ("악화" if rb > ra else "동일")
    per_q["변화"] = per_q.apply(verdict, axis=1)
    st.write(per_q["변화"].value_counts().to_dict())
st.dataframe(per_q, hide_index=True, use_container_width=True)

st.subheader("답변 판정 (사람)")
st.caption("Answer Accuracy 는 자동 계산하지 않습니다. 참고 답변과 비교해 직접 판정하세요.")
judge_exp = st.selectbox("판정할 실험", picked, format_func=label.get)
for r in [x for x in res[judge_exp] if x.get("answer")][:50]:
    with st.expander(f"{r['question_id']} · {r['validation_status']} · 현재 판정: {r['answer_correct']}"):
        st.markdown(f"**Q.** {r['question']}")
        st.markdown(f"**참고 답변:** {r.get('reference_answer') or '(없음)'}")
        st.markdown(f"**생성 답변:**\n\n{r['answer']}")
        c1, c2, c3 = st.columns(3)
        if c1.button("정답", key=f"y{r['run_id']}"):
            set_answer_judgement(judge_exp, r["run_id"], True)
            st.rerun()
        if c2.button("오답", key=f"n{r['run_id']}"):
            set_answer_judgement(judge_exp, r["run_id"], False)
            st.rerun()
        if c3.button("판정 취소", key=f"c{r['run_id']}"):
            set_answer_judgement(judge_exp, r["run_id"], None)
            st.rerun()

st.subheader("리포트 내보내기 (Notion 붙여넣기용)")
md = ["# 실험 비교 리포트", ""]
for i in picked:
    e = by_id[i]
    md += [f"## {e['name']} (`{i}`)", f"- 담당자: {e['owner']}", f"- 목적: {e['purpose'] or ''}",
           f"- 가설: {e['hypothesis'] or ''}", f"- 기준 실험: {e['parent_experiment_id'] or '-'}",
           f"- 변경 요소: `{e['changed_fields']}`", f"- 데이터셋: {e['dataset_name']} ({e['dataset_version']})",
           f"- 인덱스: {e['index_version']} · config_hash `{e['pipeline_config_hash']}` · git `{e['git_commit_sha']}`",
           f"- 채택 여부: ", ""]
md += ["## 지표", "", summary.to_markdown(), "", "## 질문별", "", per_q.to_markdown(index=False) if not per_q.empty else "",
       "", "## 실패 사례", "", "(위 표에서 '악화' 또는 rank 가 비어 있는 문항을 분석해 기록)"]
md_text = "\n".join(md)
c1, c2 = st.columns(2)
c1.download_button("Markdown", md_text, "experiment_report.md")
c2.download_button("CSV (질문별)", per_q.to_csv(index=False), "per_question.csv")
with st.expander("미리보기"):
    st.markdown(md_text)
