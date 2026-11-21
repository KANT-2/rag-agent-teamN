"""Stage 3 — Embedding Lab: 텍스트 간 코사인 유사도를 직접 계산해 본다."""
from common import page_setup, session_model_catalog, session_openai_key  # noqa: I001

import numpy as np
import pandas as pd
import streamlit as st

from app.config import EmbedConfig
from app.core.embedding.embedders import cosine_similarity_matrix, get_embedder

page_setup("🧭 Embedding Lab")
st.markdown(r"코사인 유사도 $\cos(a,b)=\frac{a\cdot b}{\|a\|\|b\|}$. 1에 가까울수록 같은 방향(의미가 비슷)입니다. "
            "`hash` 는 글자 n-gram 만 보는 비교용 기준선입니다 — 의미가 같아도 단어가 다르면 유사도가 낮습니다.")

c1, c2 = st.columns(2)
provider = c1.selectbox("provider", ["sentence_transformers", "hash", "openai"])
if provider == "openai":
    catalog = session_model_catalog()
    model = c2.selectbox("OpenAI 임베딩 모델", [*catalog["embedding_options"], None], format_func=lambda value: value or "직접 입력")
    if model is None:
        model = c2.text_input("모델명", "text-embedding-3-small")
    if catalog["status"] != "ok":
        c2.caption("OpenAI 목록을 불러올 수 없습니다. 키를 확인하거나 모델명을 직접 입력하세요.")
else:
    model = c2.text_input("model", "intfloat/multilingual-e5-small" if provider == "sentence_transformers" else "hash")
default = "query: 종이가 끼었어요\npassage: 용지 걸림을 해결하는 방법\npassage: 무선 LAN 설정 방법\npassage: 잉크 카트리지 교체"
st.caption("e5 계열은 `query: ` / `passage: ` 접두어를 학습에 사용했습니다. 접두어를 빼고 비교해 보세요.")
texts = [t for t in st.text_area("텍스트 (한 줄에 하나)", default, height=150).split("\n") if t.strip()]

if st.button("임베딩 & 유사도 계산", type="primary") and texts:
    cfg = EmbedConfig(provider=provider, model=model, query_prefix="", passage_prefix="")
    try:
        emb = get_embedder(cfg, openai_api_key=session_openai_key())
        vecs = emb.embed_passages(texts)
    except Exception as e:
        st.error(f"{type(e).__name__}: {e}")
        st.stop()
    st.write({"model": emb.name, "dim": int(vecs.shape[1]),
              "norms": [round(float(n), 4) for n in np.linalg.norm(vecs, axis=1)]})
    sim = cosine_similarity_matrix(vecs, vecs)
    labels = [t[:30] for t in texts]
    st.dataframe(pd.DataFrame(sim, index=labels, columns=labels).style.format("{:.3f}").background_gradient(axis=None),
                 use_container_width=True)
    with st.expander("벡터 앞 16차원"):
        st.dataframe(pd.DataFrame(vecs[:, :16], index=labels).round(4))
    st.download_button("전체 벡터 CSV", pd.DataFrame(vecs, index=labels).to_csv(), "vectors.csv")
