"""검색 Lab — Dense, BM25, RRF 및 재정렬 결과를 비교한다."""
from common import default_config, index_picker, page_setup, results_df, session_openai_key  # noqa: I001

import numpy as np
import pandas as pd
import streamlit as st

from app.config import PipelineConfig
from app.core.embedding.embedders import cosine_similarity_matrix
from app.observability.tracer import Tracer
from app.pipeline.index_store import load_index
from app.pipeline.online import retrieve

page_setup("🔎 Retrieval Lab")
iv = index_picker()
if not iv:
    st.stop()
idx = load_index(iv)

with st.sidebar:
    st.subheader("검색 파라미터")
    index = st.selectbox("검색 인덱스", list(idx.indexes), format_func=lambda name: f"{name} · {idx.indexes[name].level}")
    info = idx.indexes[index]
    top_k = st.slider("top_k", 1, 50, 10)
    model_filter = st.checkbox("질문의 모델명으로 필터", True)
    exact = st.checkbox("Qdrant exact search", False, disabled=info.embedder is None)
    st.markdown("**BM25**")
    bm25_params = {
        "index": index,
        "k1": st.slider("k1", 0.0, 3.0, 1.5, 0.1),
        "b": st.slider("b", 0.0, 1.0, 0.75, 0.05),
        "tokenizer": st.selectbox("tokenizer", ["kiwi", "whitespace", "char_bigram"]),
    }
    st.markdown("**RRF**")
    rrf_k = st.slider("rrf k", 1, 200, 60, disabled=info.embedder is None)
    candidate_k = st.slider("검색기별 후보 수", 5, 100, 30, disabled=info.embedder is None)
    st.markdown("**Re-ranking**")
    use_rerank = st.checkbox("Cross-encoder 재순위 (CPU 에서 수 초)", False)
    rerank_k = st.slider("rerank 후보 수", 5, 50, 20, disabled=not use_rerank)

question = st.text_input("질문", "MFC-L2800DW 에서 용지 걸림이 발생하면 어떻게 하나요?")
if not st.button("검색 실행", type="primary"):
    st.stop()

retrievers = [{"op": "bm25", "params": bm25_params}]
fuse = None
if info.embedder is not None:
    bm25_params["top_k"] = candidate_k
    retrievers.insert(0, {"op": "dense", "params": {"index": index, "top_k": candidate_k, "exact": exact}})
    fuse = {"op": "rrf", "params": {"k": rrf_k}}
cfg = PipelineConfig.model_validate({
    **default_config().model_dump(),
    **idx.pipeline,
    "retrieval": [{"name": "search", "retrievers": retrievers, "fuse": fuse,
                   "top_k": max(top_k, rerank_k) if use_rerank else top_k, "use_model_filter": model_filter}],
    "post": [{"op": "rerank", "params": {"top_k": top_k}}] if use_rerank else [],
})
tracer = Tracer(stage_type="online")
with st.spinner("검색 중…"):
    try:
        final, parts, ctx = retrieve(question, cfg, idx, tracer, openai_api_key=session_openai_key())
    except (RuntimeError, ValueError) as exc:
        st.error(str(exc))
        st.stop()

q = ctx.query
st.caption(f"정규화: `{q.normalized}` · 탐지 모델: {q.detected_models} · 적용 필터: {ctx.model_filter or '없음'} · "
           f"trace_id: `{tracer.trace_id}`")

sparse = parts["bm25"][:top_k]
if info.embedder is None:
    views = [("BM25", sparse, ())]
else:
    dense = parts["dense"][:top_k]
    hybrid = parts["first_stage"][:top_k]
    views = [("Dense (cosine)", dense, ()), ("BM25", sparse, ()), ("Hybrid RRF", hybrid, ("ranks",))]

for col, (name, results, extra) in zip(st.columns(len(views)), views):
    with col:
        st.markdown(f"**{name}**")
        if results:
            df = results_df([hit.model_dump() for hit in results], extra)
            st.dataframe(df[["rank", "score", "pdf_pages", "section", *extra]], hide_index=True)
        else:
            st.info("검색 결과가 없습니다.")

if info.embedder is not None:
    st.subheader("같은 청크가 검색기마다 몇 위였나")
    dr = {hit.chunk_id: hit.rank for hit in parts["dense"]}
    br = {hit.chunk_id: hit.rank for hit in parts["bm25"]}
    hs = {hit.chunk_id: hit for hit in hybrid}
    all_ids = dict.fromkeys(hit.chunk_id for hit in [*hybrid, *dense, *sparse])
    if all_ids:
        comparison = pd.DataFrame([
            {"chunk_id": cid, "section": idx.by_id[cid].section_title, "pdf_pages": idx.by_id[cid].pdf_pages,
             "dense_rank": dr.get(cid), "bm25_rank": br.get(cid),
             "hybrid_rank": hs[cid].rank if cid in hs else None,
             "rrf_score": round(hs[cid].score, 5) if cid in hs else None}
            for cid in all_ids
        ])
        st.dataframe(comparison.sort_values("hybrid_rank", na_position="last"), hide_index=True)
    st.caption("RRF(d) = Σ 1/(k + rank). 두 검색기 모두 상위면 점수가 합산되어 올라갑니다.")

st.subheader("BM25 점수 분해")
for hit in sparse[:5]:
    with st.expander(f"#{hit.rank} {hit.score:.3f} · {hit.section_title} · 문서길이 {hit.details['doc_len']} "
                     f"(avgdl {hit.details['avgdl']})"):
        st.dataframe(pd.DataFrame([{"term": term, **values} for term, values in hit.details["contributions"].items()]),
                     hide_index=True)
        st.text(hit.text[:800])

if info.embedder is not None:
    with st.expander("교육용: NumPy 코사인 유사도와 Qdrant 결과 비교"):
        allowed = ctx.allowed_positions(index)
        members = [(cid, row) for pos, (cid, row) in enumerate(zip(info.chunk_ids, info.rows))
                   if row is not None and (allowed is None or pos in allowed)]
        if members:
            chunk_ids, rows = zip(*members)
            vecs = idx.vectors()[list(rows)]
            scores = cosine_similarity_matrix(vecs, ctx.query_vector(index)[None, :]).ravel()
            top = np.argsort(-scores)[:top_k]
            st.dataframe(pd.DataFrame([
                {"numpy_rank": rank, "cosine": round(float(scores[j]), 5), "chunk_id": chunk_ids[j],
                 "qdrant_rank": dr.get(chunk_ids[j])}
                for rank, j in enumerate(top, 1)
            ]), hide_index=True)
            st.caption("Qdrant의 HNSW 근사 검색은 전수 비교와 순위가 다를 수 있습니다.")

if use_rerank:
    st.subheader("Re-ranking 전/후")
    st.dataframe(pd.DataFrame([
        {"new_rank": hit.rank, "original_rank": hit.details["original_rank"], "Δ": hit.details["rank_change"],
         "rerank_score": round(hit.score, 4), "section": hit.section_title, "pdf_pages": hit.pdf_pages,
         "chunk_id": hit.chunk_id}
        for hit in final
    ]), hide_index=True)
    st.caption("Δ>0 = 순위 상승. 1차 후보에 정답이 없으면 재순위로도 찾을 수 없습니다.")

st.info(f"이 검색의 전체 단계 기록은 Trace Explorer 에서 trace_id `{tracer.trace_id}` 로 볼 수 있습니다.")
