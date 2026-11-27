/** 내부 코드 → 화면 이름. 코드와 ID 는 화면에 그대로 쓰지 않고, 필요하면 툴팁(data-tip)으로만 보여 준다. */

export const JOB_KIND_LABELS = { reproduce_record: "기록 재현", build_submission_index: "제출 준비",
  run_experiment: "실험 실행", run_record: "서버 실험" };

const FIELD_LABELS = {
  collection:"벡터 저장소", vector_dim:"벡터 차원", vector_norm:"벡터 크기 (L2)", filter:"검색 조건", scope:"검색 범위", included:"포함한 근거", excluded:"제외한 근거",
  index:"검색 인덱스", exact:"정확 검색 사용", rrf_k:"순위 결합 상수", similarity_threshold:"유사도 하한", min_results:"최소 결과 수", max_groups:"최대 근거 묶음", max_extra_chars:"추가 문자 한도", compact_level:"기본 청크 계층", group_level:"근거 묶음 계층", first_stage_floor:"초기 검색 최소 순위",
  index_version:"벡터 캐시 ID", pdfs:"입력 문서", chunks:"청크", vectors:"벡터", index_cache:"벡터 캐시 사용", rebuilt:"재생성", levels:"청크 계층", request:"검색 요청", query_vector:"질문 벡터", retrieved:"검색 근거", query:"검색 질문", filters:"검색 조건",
  question: "질문", answer: "답변", final_answer: "최종 답변", reference_answer: "참고 답변", text: "본문",
  source_file: "문서", pdf_page: "PDF 쪽", pdf_pages: "PDF 쪽", printed_page: "인쇄 쪽", printed_pages: "인쇄 쪽",
  section_title: "섹션", section_path: "문서 경로", chunk_id: "청크", document_id: "문서 ID", rank: "순위", score: "점수",
  stage: "단계", operator: "연산자", status: "상태", duration_ms: "실행 시간 (ms)", total_ms: "전체 시간 (ms)",
  input: "입력", output: "출력", config: "설정", params: "매개변수", summary: "요약", results: "결과", rows: "결과 항목",
  count: "개수", n_cases: "문항 수", n_questions: "문항 수", chunk_count: "청크 수", token_count: "토큰 수", page_count: "쪽 수",
  applicable_models: "적용 모델", model_scope_basis: "모델 범위", level: "청크 계층", parent_id: "상위 청크", method: "처리 방법",
  char_start: "원문 시작 위치", char_end: "원문 끝 위치", vector_row: "벡터 행", embedding_dim: "임베딩 차원",
  hypothesis: "가설", conclusion: "결론", expected_result: "예상 결과", observed_result: "관찰 결과",
  falsification_criteria: "반증 기준", unexpected: "예상과 다른 점", decision_rationale: "판단 근거", next_plan: "다음 실험",
  verdict: "결과 판단", decision: "채택 판단", causes: "원인", evidence: "근거", limitations: "한계", notes: "메모",
  before: "변경 전", after: "변경 후", delta: "차이", complete: "근거 충족", partial: "일부 충족", missing: "근거 누락",
  model: "모델", top_k: "후보 수", max_tokens: "토큰 한도", overlap: "겹침", size: "청크 크기",
  normalize: "정규화", weight: "가중치", tokenizer: "토크나이저", dim: "차원", batch_size: "배치 크기", enabled: "사용 여부",
  extract_tables: "표 추출", strip_breadcrumb: "탐색 경로 제거", extract_links: "링크 추출", extract_images: "이미지 추출", section_path_policy: "문서 경로 기준",
  base_parser: "기본 파서", missing_pages: "누락 페이지 처리", unmatched_files: "미일치 문서 처리", overlap_chars: "겹침 문자 수", max_chars: "최대 문자 수", min_chars: "최소 문자 수",
  owner: "작성자", created_by: "작성자", activated_by: "제출자", finished_by: "종료자", updated_by: "수정자",
  created_at: "생성 시각", updated_at: "수정 시각", started_at: "시작 시각", completed_at: "완료 시각",
  source: "출처", pages: "쪽", documents: "문서", errors: "오류", error: "오류", validation: "검증", metrics: "지표",
  hit: "적중", hit_rate: "적중률", recall: "재현율", precision: "정밀도", accuracy: "정확도", coverage: "근거 포함률",
};
export const fieldLabel = key => FIELD_LABELS[key] || key.replace(/_/g, " ");

const REPRODUCTION_LABELS = {
  shared: "재현 전", reproducing: "재현 중", reproduced: "재현 확인",
  diverged: "결과 차이", failed: "재현 실패", reproduction: "재현 실행",
};

export function reproductionLabel(state, { detailed = false } = {}) {
  if (detailed && state === "diverged") return "결과 차이 있음";
  return REPRODUCTION_LABELS[state] || state;
}

const STAGES = {
  build_trace: "문서 처리 과정",
  stages: "단계별 실행 기록",
  "context.budget": "최종 문맥 구성",
  "post.expand_evidence_groups": "근거 묶음 확장",
  "query.raw": "질문 전처리",
  "fuse.rrf": "검색 결과 결합",
  expand_evidence_groups: "근거 묶음 확장",
  build_index: "문서 처리 전체",
  index_text: "검색용 본문 구성",
  vector_indexing: "벡터 DB 등록",
  "retrieve.dense": "벡터 검색",
  "retrieve.bm25": "키워드 검색",
  document_processing: "문서 전처리",
  query_processing: "질문 전처리",
  query_embedding: "질문 임베딩",
  dense_retrieval: "벡터 검색",
  bm25_retrieval: "키워드 검색",
  rrf_fusion: "검색 결과 결합",
  reranking: "리랭킹",
  context_assembly: "답변 근거 선택",
  prompt_construction: "프롬프트 구성",
  llm_generation: "답변 생성",
  citation_validation: "출처 검증",
  rag_pipeline: "전체 파이프라인",
  parse: "문서 파싱",
  chunking: "청킹",
  embedding: "임베딩",
  pdf_parsing: "문서 파싱",
};

export function stageLabel(path) {
  const name = path.replace(/^.*\//, "").replace(/\.jsonl$/, "");
  return STAGES[name] || name.replace(/_/g, " ");
}
