"""Stage 1 — PDF Parsing Lab / Document Explorer."""
from common import page_setup  # noqa: I001

import pandas as pd
import pymupdf
import streamlit as st

from app.config import ParseConfig
from app.core.parsing.pymupdf_parser import parse_pdf
from app.pipeline.offline import list_pdfs

page_setup("📄 Document Explorer · Parsing Lab")
st.markdown("PDF 원본 페이지와 **파서가 추출한 텍스트**를 나란히 비교합니다. "
            "breadcrumb(`Home > …`)·페이지 라벨이 어떻게 분리되는지, 표가 본문에 어떻게 섞이는지 관찰하세요.")

pdfs = list_pdfs()
if not pdfs:
    st.error("data/pdfs 에 PDF 가 없습니다")
    st.stop()


@st.cache_data(show_spinner="전체 문서 파싱 중…")
def parse_all(path: str, strip: bool):
    doc, pages = parse_pdf(pdfs[[str(p) for p in pdfs].index(path)], ParseConfig(strip_breadcrumb=strip))
    return doc.model_dump(), [p.model_dump() for p in pages]


c1, c2 = st.columns([2, 1])
pdf = c1.selectbox("문서", [str(p) for p in pdfs], format_func=lambda p: p.split("/")[-1])
strip = c2.checkbox("breadcrumb 분리", value=True)
doc, pages = parse_all(pdf, strip)

st.write({"title": doc["title"][:120], "pages": doc["page_count"], "sha256": doc["sha256"][:16],
          "document_models (표지)": doc["document_models"]})

tab_page, tab_struct, tab_stats = st.tabs(["페이지 비교", "문서 구조 (TOC)", "파싱 통계"])

with tab_page:
    pno = st.number_input("PDF 페이지 (1-based)", 1, doc["page_count"], min(41, doc["page_count"]))
    p = pages[pno - 1]
    st.caption(f"인쇄 페이지 라벨: **{p['printed_page']}** · 섹션: {' > '.join(p['section_path'])} · "
               f"파싱 {p['parse_ms']:.1f} ms · 오류: {p['errors'] or '없음'}")
    left, right = st.columns(2)
    with left:
        st.markdown("**PDF 원본**")
        d = pymupdf.open(pdf)
        pix = d[pno - 1].get_pixmap(dpi=90)
        st.image(pix.tobytes("png"))
    with right:
        view = st.radio("보기", ["정제 텍스트 (청킹 입력)", "원문 raw text", "표 추출 (find_tables)"], horizontal=True)
        if view.startswith("정제"):
            st.markdown(f"breadcrumb: `{' > '.join(p['breadcrumb'])}`")
            st.text_area("text", p["text"], height=600, label_visibility="collapsed")
        elif view.startswith("원문"):
            st.text_area("raw", p["raw_text"], height=600, label_visibility="collapsed")
        else:
            d = pymupdf.open(pdf)
            tabs = d[pno - 1].find_tables().tables
            if not tabs:
                st.info("이 페이지에서 표를 찾지 못했습니다")
            for i, t in enumerate(tabs, 1):
                st.markdown(f"**표 {i}** bbox={[round(x) for x in t.bbox]}")
                st.markdown(t.to_markdown())
            st.caption("본문 텍스트에서는 표 셀이 줄바꿈으로 나열되어 행/열 관계가 사라집니다 → 정보 손실 비교 포인트")
        st.markdown(f"본문에 등장한 모델명: {', '.join(p['models_mentioned']) or '없음'}")

with tab_struct:
    d = pymupdf.open(pdf)
    toc = d.get_toc()
    st.dataframe(pd.DataFrame([{"level": lv, "title": "  " * (lv - 1) + t, "pdf_page": pg} for lv, t, pg in toc]),
                 hide_index=True, use_container_width=True, height=500)

with tab_stats:
    df = pd.DataFrame([{"pdf_page": x["pdf_page"], "printed": x["printed_page"], "chars": len(x["text"]),
                        "models": len(x["models_mentioned"]), "errors": ", ".join(x["errors"]),
                        "parse_ms": round(x["parse_ms"], 2), "section": x["section_title"]} for x in pages])
    st.metric("빈/실패 페이지", int((df["errors"] != "").sum()))
    st.bar_chart(df.set_index("pdf_page")["chars"])
    st.dataframe(df[df["errors"] != ""], hide_index=True, use_container_width=True)
    st.caption(f"총 파싱 시간 {df['parse_ms'].sum():.0f} ms (페이지 평균 {df['parse_ms'].mean():.2f} ms)")
