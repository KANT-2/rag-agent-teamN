/** Normalize descriptions supplied by operator schemas without changing persisted settings. */
const ENDINGS = {
 '않습니다':'않아요','없습니다':'없어요','있습니다':'있어요','합니다':'해요',
 '따릅니다':'따라요','뺍니다':'빼요','넣습니다':'넣어요','만듭니다':'만들어요','바뀝니다':'바뀌어요',
 '뽑습니다':'꺼내요','찾습니다':'찾아요','합칩니다':'합쳐요','더합니다':'더해요','넘깁니다':'넘겨요',
 '남깁니다':'남겨요','셉니다':'세요','둡니다':'둬요','느립니다':'느려요',
};
export function helpCopy(text) {
  let result = String(text || '').replace(/([가-힣])입니다/g, (_,last) => last + ((last.charCodeAt(0)-0xac00)%28 ? '이에요' : '예요'));
  for (const [from,to] of Object.entries(ENDINGS)) result=result.replaceAll(from,to);
  return result;
}
export const operatorName = (name, fallback) => ({
 pymupdf:'구역별로 글 읽기 (PyMuPDF)', pdfplumber:'글자 배치로 줄 읽기 (pdfplumber)',
 pymupdf4llm:'제목과 목록 살려 읽기 (Markdown)', dense:'뜻으로 찾기 (벡터 검색)', bm25:'단어로 찾기 (BM25)',
 rrf:'두 검색의 순위 합치기 (RRF)', mock:'비용 없이 답변 흐름 연습하기 (Mock)', hash:'비용 없이 검색 흐름 연습하기 (Hash)',
}[name] || fallback);
