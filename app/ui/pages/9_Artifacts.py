"""SQLite에 저장된 파이프라인 산출물을 조회한다."""
from common import page_setup  # noqa: I001

from pathlib import Path

import streamlit as st

from app.storage.artifacts import import_legacy_artifacts, list_artifacts, read_array, read_bytes, read_json, read_jsonl

page_setup("산출물")

CATEGORY_LABELS = {
    "runs": "질문 실행",
    "experiments": "실험 결과",
    "traces": "Trace 입출력",
    "indexes": "인덱스 · 청크 · 벡터",
    "parsed": "PDF 파싱 결과",
}
PAGE_SIZE = 50


def reset_page():
    st.session_state["artifact_list_page"] = 1


with st.expander("기존 산출물 가져오기"):
    st.caption("기존 파일을 SQLite로 복사합니다. 이미 가져온 항목은 건너뜁니다.")
    if st.button("기존 파일 가져오기"):
        count = import_legacy_artifacts()
        st.success(f"{count}개 산출물을 가져왔습니다." if count else "새로 가져올 파일이 없습니다.")

col_category, col_search, col_page = st.columns([2, 3, 1])
category = col_category.selectbox("유형", list(CATEGORY_LABELS), format_func=CATEGORY_LABELS.get, on_change=reset_page)
search = col_search.text_input("산출물 이름 또는 ID 검색", on_change=reset_page)
page = col_page.number_input("목록 페이지", min_value=1, step=1, key="artifact_list_page", help="페이지당 50개")
items = list_artifacts(category, search.strip(), limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
if not items:
    st.info("선택한 조건에 맞는 산출물이 없습니다.")
    st.stop()

by_path = {item["path"]: item for item in items}
path = st.selectbox("산출물", list(by_path))
item = by_path[path]
st.caption(f"{item['byte_count']:,}바이트 · 저장 시각 {item['updated_at']}")
mime_types = {"json": "application/json", "jsonl": "application/x-ndjson", "npy": "application/octet-stream"}
st.download_button("다운로드", lambda: read_bytes(path), file_name=Path(path).name,
                   mime=mime_types[item["format"]], on_click="ignore")

try:
    if item["format"] == "json":
        st.json(read_json(path), expanded=1)
    elif item["format"] == "jsonl":
        rows = read_jsonl(path)
        if rows:
            label = "레코드" if category != "parsed" else "PDF 페이지"
            record = st.number_input(label, 1, len(rows), 1, key=f"row_{path}")
            st.caption(f"전체 {len(rows):,}개")
            st.json(rows[record - 1], expanded=1)
        else:
            st.info("저장된 레코드가 없습니다.")
    else:
        vectors = read_array(path)
        st.write({"크기": list(vectors.shape), "자료형": str(vectors.dtype)})
        if vectors.ndim == 2 and len(vectors):
            row = st.number_input("벡터 행", 1, len(vectors), 1, key=f"row_{path}")
            st.dataframe({"성분": vectors[row - 1]}, height=300)
except (OSError, ValueError) as exc:
    st.error(f"산출물을 읽을 수 없습니다. {exc}")
