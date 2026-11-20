"""Stage 2 — Chunking Lab."""
from common import page_setup  # noqa: I001

import pandas as pd
import streamlit as st

from app.config import ChunkConfig, ParseConfig, PipelineConfig
from app.core.chunking.chunkers import chunk_stats
from app.core.chunking.levels import build_levels
from app.core.chunking.stream import build_stream
from app.core.parsing.pymupdf_parser import parse_pdf
from app.pipeline.offline import list_pdfs

page_setup("✂️ Chunking Lab")
st.markdown("청킹은 문서 처리만 하므로(임베딩 X) 즉시 실행됩니다. 검색 성능 비교는 이 설정으로 인덱스를 빌드한 뒤 "
            "Experiments 에서 측정하세요.")

pdfs = list_pdfs()
if not pdfs:
    st.warning("data/pdfs에 PDF가 없습니다.")
    st.stop()


@st.cache_data(show_spinner="파싱 중…")
def stream_for(path: str):
    doc, pages = parse_pdf(next(p for p in pdfs if str(p) == path), ParseConfig())
    return build_stream(doc, pages)


with st.sidebar:
    pdf = st.selectbox("문서", [str(p) for p in pdfs], format_func=lambda p: p.split("/")[-1])
    method = st.selectbox("방식", ["section", "recursive", "fixed"])
    size = st.slider("chunk_size (문자)", 100, 2000, 600, 50)
    overlap = st.slider("chunk_overlap (문자)", 0, min(500, size - 1), 100, 10)
    prepend = st.checkbox("섹션 경로를 검색 텍스트 앞에 붙이기", True)

stream = stream_for(pdf)
cfg = ChunkConfig(method=method, chunk_size=size, chunk_overlap=overlap, prepend_section_title=prepend)
pipeline = PipelineConfig.model_validate({"chunk": cfg.model_dump()})
chunks = build_levels(stream, pipeline.chunking, cfg)
if not chunks:
    st.info("이 문서에는 청킹할 텍스트가 없습니다.")
    st.stop()
stats = chunk_stats(chunks)

c = st.columns(5)
c[0].metric("청크 수", stats["count"])
c[1].metric("평균 길이", stats["chars_avg"])
c[2].metric("최소", stats["chars_min"])
c[3].metric("최대", stats["chars_max"])
c[4].metric("모델 명시 청크", stats["model_scope"]["explicit"])
st.caption(f"적용 모델 판단 근거: {stats['model_scope']} — explicit=모델 블록 안, document_default=문서 전체 모델로 가정")

tab_dist, tab_browse, tab_page = st.tabs(["길이 분포", "청크 탐색", "원문 vs 청크 경계"])
with tab_dist:
    lens = pd.Series([len(ch.text) for ch in chunks])
    hist = pd.cut(lens, bins=20).value_counts().sort_index()
    st.bar_chart(pd.DataFrame({"count": hist.values}, index=[str(i) for i in hist.index]))

with tab_browse:
    q = st.text_input("텍스트/섹션 필터")
    rows = [ch for ch in chunks if not q or q in ch.text or q in ch.section_title]
    df = pd.DataFrame([{"chunk_id": ch.chunk_id, "pdf_pages": ch.pdf_pages, "printed": ch.printed_pages,
                        "section": ch.section_title, "chars": len(ch.text), "tokens≈": ch.token_count,
                        "scope": ch.model_scope_basis, "models": ", ".join(ch.applicable_models)} for ch in rows])
    st.dataframe(df, hide_index=True, use_container_width=True, height=300)
    if rows:
        pick = st.selectbox("청크 상세", [ch.chunk_id for ch in rows])
        ch = next(x for x in rows if x.chunk_id == pick)
        st.json({k: v for k, v in ch.model_dump().items() if k != "text"}, expanded=False)
        st.text_area("본문", ch.text, height=250)

with tab_page:
    pages = sorted(stream.page_starts)
    pno = st.selectbox("PDF 페이지", pages, index=min(30, len(pages) - 1))
    start = stream.page_starts[pno]
    nxt = [stream.page_starts[p] for p in pages if p > pno]
    end = nxt[0] if nxt else len(stream.text)
    on_page = [ch for ch in chunks if ch.char_start < end and ch.char_end > start]
    left, right = st.columns(2)
    with left:
        st.markdown("**원문 (청크 경계 = ▌n)**")
        marks = sorted({(max(ch.char_start, start), f"▌{ch.chunk_index}") for ch in on_page})
        out, pos = [], start
        for off, tag in marks:
            out.append(stream.text[pos:off])
            out.append(f"\n{tag}\n")
            pos = off
        out.append(stream.text[pos:end])
        st.text_area("source", "".join(out), height=600, label_visibility="collapsed")
    with right:
        st.markdown(f"**이 페이지에 걸친 청크 {len(on_page)}개**")
        for ch in on_page:
            with st.expander(f"#{ch.chunk_index} · {len(ch.text)}자 · p{ch.pdf_pages} · {ch.model_scope_basis}"):
                st.caption(", ".join(ch.applicable_models))
                st.text(ch.text)
