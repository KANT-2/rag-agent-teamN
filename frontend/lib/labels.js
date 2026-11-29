/** 내부 코드 → 화면 이름. 코드와 ID 는 화면에 그대로 쓰지 않고, 필요하면 툴팁(data-tip)으로만 보여 준다. */

export const JOB_KIND_LABELS = { reproduce_record: "기록 재현", build_submission_index: "제출 준비",
  run_experiment: "실험 실행", run_record: "서버 실험" };

export const JOB_STATUS_LABELS = { running: "실행 중", queued: "대기", failed: "실패", done: "완료", cancelled: "취소" };
export const JOB_STATUS_TONES = { running: "info", queued: "neutral", failed: "err", done: "ok", cancelled: "neutral" };

const FIELD_LABELS = {
  n: "항목 수",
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
const REPORT_FIELDS = {
  ce: ["교차 인코더 재정렬", "", "질문과 근거 후보를 함께 평가해 검색 순서를 다시 정한 조건입니다."],
  scorable: ["근거 평가 가능", "문항", "필수 근거가 지정되어 충족 여부를 평가할 수 있는 문항입니다."],
  full_evidence_n: ["필수 근거 충족", "문항", "보고서가 선택한 조건에서 필수 근거를 모두 확보한 문항 수입니다."],
  completed_native_comparisons: ["완료한 조건별 평가", "회", "각 비교 조건에서 실행한 문항 평가 횟수의 합계입니다."],
  n: ["전체 문항 수", "문항", "이 분석에 포함된 전체 문항 수입니다."],
  fixed_30: ["고정 30문항 포함", "", "토큰 사용량을 대조한 고정 30문항에 포함되는지 표시합니다."],
  diagnostic_49: ["진단 49문항 분류", "", "진단 문항이면 적용 범위가 같은지 여러 개인지 표시합니다."],
  modeled_30_tokens: ["30문항 예상 사용량", "토큰", "고정된 30문항 구성으로 계산한 예상 토큰 수입니다."],
  new_api_cost: ["신규 API 비용", "달러", "이 보고서에 기록된 신규 API 요청의 합산 비용입니다."],
};
Object.assign(FIELD_LABELS, {
  before_ce: "변경 전 · 교차 인코더 재정렬", budget_ce: "계층형 묶음 · 교차 인코더 재정렬",
  overlap_ce: "오버랩 보존 · 교차 인코더 재정렬", before_original: "변경 전 · 기존 순위",
  budget_original: "계층형 묶음 · 기존 순위", overlap_original: "오버랩 보존 · 기존 순위",
  multiple_scopes: "여러 적용 범위", same_scope: "동일 적용 범위",
}, Object.fromEntries(Object.entries(REPORT_FIELDS).filter(([key]) => key !== "n").map(([key, [label]]) => [key, label])));
export const fieldUnit = key => REPORT_FIELDS[key]?.[1];

export const fieldLabel = key => FIELD_LABELS[key] || key.replace(/_/g, " ");

const REPRODUCTION_LABELS = {
  shared: "재현 전", reproducing: "재현 중", reproduced: "재현 확인",
  diverged: "결과 차이", failed: "재현 실패", reproduction: "재현 실행",
};

export function reproductionLabel(state) {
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

/** 목록과 비교 화면에 사용하는 지표의 표시 순서와 단위. */
export const METRICS = [
  { key: "answer_accuracy", label: "생성 답변 정답률", higher: true, ratio: true,
    help: "저장된 정오 판정이 있는 생성 답변 중 정답의 비율입니다." },
  { key: "hit@5", label: "Hit@5", higher: true, ratio: true,
    help: "상위 5개 검색 결과 안에 정답 근거가 있는 질문의 비율입니다. 높을수록 좋습니다." },
  { key: "mrr@10", label: "MRR@10", higher: true, ratio: true,
    help: "첫 정답 근거가 얼마나 앞에 나오는지 나타냅니다. 1위는 1, 2위는 0.5, 10위 밖은 0으로 평균을 냅니다. 높을수록 좋습니다." },
  { key: "recall@10", label: "Recall@10", higher: true, ratio: true,
    help: "필요한 정답 근거 중 상위 10개 검색 결과에서 찾은 비율입니다. 높을수록 좋습니다." },
  { key: "page_ndcg@10", label: "Page nDCG@10", higher: true, ratio: true,
    help: "정답 페이지를 검색 결과의 앞쪽에 배치했는지 평가한 점수입니다. 0~1 사이이며 높을수록 좋습니다." },
  { key: "context_evidence_complete_rate", label: "근거 완비", tooltipLabel: "근거 충족률", higher: true, ratio: true,
    help: "답변에 전달한 최종 근거가 질문에 필요한 근거를 모두 포함한 비율입니다. 높을수록 좋습니다." },
  { key: "citation_valid_rate", label: "인용 유효", tooltipLabel: "인용 유효율", higher: true, ratio: true,
    help: "답변이 인용한 문서와 페이지가 유효한 비율입니다. 높을수록 좋습니다." },
  { key: "unsupported_answer_rate", label: "근거 없는 답", tooltipLabel: "근거 없는 답변", higher: false, ratio: true,
    help: "제공한 근거로 뒷받침하지 못하는 답변의 비율입니다. 낮을수록 좋습니다." },
  { key: "abstention_on_answerable_rate", label: "답할 수 있는데 거절", tooltipLabel: "불필요한 답변 거절", higher: false, ratio: true,
    help: "답할 수 있는 질문에서 답변을 거절한 비율입니다. 낮을수록 좋습니다." },
  { key: "latency_p50_ms", label: "지연 P50", tooltipLabel: "응답 시간 P50", higher: false, unit: "ms",
    help: "응답 시간의 중앙값입니다. 전체 질문의 절반은 이 시간 안에 처리됐습니다. 낮을수록 빠릅니다." },
  { key: "cost_avg_usd", label: "문항당 비용", higher: false, unit: "$",
    help: "질문 하나를 처리하는 데 든 평균 API 비용입니다. 미국 달러 기준입니다." },
];

const METRIC_HELP = {
  ...Object.fromEntries(Object.entries(REPORT_FIELDS).map(([key, [label, unit, help]]) => [key, {label, unit, help}])),
  ...Object.fromEntries(METRICS.map(metric => [metric.key, metric])),
  "hit@1": { label: "Hit@1", help: "첫 번째 검색 결과에 정답 근거가 있는 질문의 비율입니다. 높을수록 좋습니다." },
  "hit@10": { label: "Hit@10", help: "상위 10개 검색 결과 안에 정답 근거가 있는 질문의 비율입니다. 높을수록 좋습니다." },
};

export const metricHelp = key => METRIC_HELP[key];

export const GROUP_LABELS={general:'일반 개발',reasoning:'추론 개발',reason_dev:'추론 개발',reason_holdout:'추론 최종 확인',general_holdout:'일반 최종 확인',official:'공식 문항',development:'개발 질문셋',holdout:'최종 확인'};
export const cohortLabel = name => GROUP_LABELS[name] || name || "집단 기록되지 않음";

const stageNames = {citation_validation:"답변 인용",context_assembly:"최종 문맥",weighted_fusion:"가중치 결합",
  rrf_fusion:"순위 결합",expand_evidence_groups:"근거 묶음 확장",expand_parent:"상위 근거 확장",
  min_score:"최소 점수",mmr:"MMR",retrieved:"저장된 검색 결과",dense:"벡터 검색",bm25:"키워드 검색"};
export const flowLabel = key => stageNames[key] || stageLabel(key || "");
const reasons = {below_min_score:"최소 점수 미달",beyond_top_k:"선택 개수 초과",token_budget:"토큰 예산 초과",
  beyond_fusion_top_k:"결합 순위 밖",beyond_mmr_top_k:"MMR 순위 밖",beyond_rerank_top_k:"재정렬 순위 밖",
  "removed_by:expand_evidence_groups":"근거 묶음 확장에서 제외",duplicate:"중복"};
export const reasonLabel = text => text.split(" + ").map(r=>reasons[r] || r).join(" + ");

// Short map labels are slot-specific where the same operator serves two purposes.
const operatorNames = {
  "parse.manual":"외부 파싱 원문", "chunk.manual":"외부 청크 목록", "embed.openai":"OpenAI 임베딩",
  "generate.openai":"OpenAI 답변 생성", "generate.mock":"모의 답변 생성", document_v1:"문서 스트림 구성",
  split_pages:"페이지 분할", split_sections:"섹션 분할", split_model_blocks:"모델 경계 분할",
  structured:"구조 단위 분할", merge_scoped:"범위 내 청크 병합", preserve_tables:"표 보존",
  group_evidence:"원문 근거 묶기", overlap_next:"다음 구간 겹침", recursive:"재귀 분할",
  text:"검색 본문 구성", title:"제목 색인", lead:"제목·도입부 색인", sentence_transformers:"로컬 임베딩",
  normalize:"질문 공백 정리", detect_models:"모델명 추출", regex_replace:"정규식 치환",
  dense:"벡터 검색", bm25:"BM25 키워드 검색", rrf:"RRF 순위 결합", weighted:"점수 가중합",
  mmr:"MMR 다양화", min_score:"최소 점수 필터", rerank:"교차 인코더 재정렬", rerank_rrf:"재정렬 순위 결합",
  expand_parent:"상위 근거 확장", expand_evidence_groups:"근거 묶음 확장", limit:"상위 후보 제한",
  budget:"토큰 예산 선택", custom:"사용자 지정 프롬프트", compact_evidence:"간결한 근거 프롬프트",
  manual_qa:"매뉴얼 질의응답", document_qa:"문서 질의응답", citations:"인용 출처 검증",
  link_expand:"문서 링크 확장", proc_link:"절차 링크 확장", spec_footnote:"사양표 각주 연결", adf_scope:"ADF 적용 범위",
};
export const operatorLabel = (slot, op, registry) =>
  operatorNames[slot+"."+op] || operatorNames[op] || registry?.[slot+"."+op]?.label || fieldLabel(op || slot);

export const pipelineLabels = {
  parse:"문서 파싱", stream:"청킹 입력", chunk:"청킹", index:"색인", query:"질문 처리", query_embedding:"질문 임베딩",
  retrieve:"검색", retrieval:"검색 후보 선택", fuse:"결합", post:"후처리", context:"근거 선택", prompt:"프롬프트", generate:"답변 생성",
  validate:"출처 검증", cache:"캐시 정책", run:"실행 정보", represent:"검색 본문", embed:"임베딩",
};
