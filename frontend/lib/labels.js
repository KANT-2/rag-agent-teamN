import { glossary, plain } from "./glossary.js";
/** 내부 코드 → 화면 이름. 코드와 ID 는 화면에 그대로 쓰지 않고, 필요하면 툴팁(data-tip)으로만 보여 준다. */
import { fmtTime, shortModel } from "./format.js";

/** Trace 단계 이름 (연산자의 trace_name 포함) */
const STAGE_LABELS = {
  rag_pipeline: "전체", query_processing: "질문 처리", query_embedding: "질문 임베딩",
  dense_retrieval: "벡터 검색", bm25_retrieval: "BM25 검색", rrf_fusion: "결과 합치기", weighted_fusion: "점수 가중합",
  reranking: "재정렬", context_assembly: "문맥 구성", prompt_construction: "프롬프트 작성", llm_generation: "답변 생성",
  citation_validation: "인용 검증", workbench_step: "단계별 작업 실행", build_index: "인덱스 빌드",
  pdf_parsing: "PDF 파싱", chunking: "청킹", embedding: "임베딩", vector_indexing: "벡터 색인", index_text: "색인 텍스트",
  expand_parent: "부모로 확장", expand_section: "섹션으로 확장", expand_neighbors: "이웃으로 확장",
  mmr: "다양성 재정렬", limit: "상위 N개", min_score: "점수 하한",
};

const STATUS_LABELS = {
  ok: "정상", error: "오류", running: "실행 중", done: "완료", failed: "실패", queued: "대기", created: "생성됨",
  ready: "준비됨", building: "빌드 중", cancelled: "취소됨",
  valid: "인용 정상", no_citation: "인용 없음", invalid_citation: "잘못된 인용", page_mismatch: "쪽 번호 불일치",
  model_mismatch: "다른 모델 근거", insufficient_evidence: "근거 부족", ambiguous_page: "인용 쪽 미확정",
};
const METHOD_LABELS = { dense: plain("dense"), bm25: plain("bm25"), hybrid: plain("hybrid"), rrf: plain("hybrid") };
export const JOB_KIND_LABELS = { run_experiment: plain("experiments"), build_index: plain("build_index"),
  build_submission_index: "공식 제출용 검색 색인 만들기" };
export const TRACE_TYPE_LABELS = { online: "질문에 답하기", offline: "검색 색인 만들기" };
export const BASIS_LABELS = { explicit: "본문에 모델 명시", document_default: "문서 기본 모델", unknown: "근거 없음" };
const LEGACY_CACHE_STAGE_LABELS = {
  pdf_parsing: "PDF 파싱", embedding: "청크 임베딩", index: "인덱스 재사용", query_embedding: "질문 임베딩",
  retrieval: "검색 (검색기·융합)", reranking: "재정렬", llm_generation: "LLM 생성", summary: "LLM 요약 (인덱스)",
};
export const CACHE_STAGE_LABELS = Object.fromEntries(Object.entries(LEGACY_CACHE_STAGE_LABELS).map(([key,value]) => [key, glossary(key)?.plain || value]));
export const CACHE_MODE_LABELS = { read_write: "읽고 쓰기", read: "읽기만", write: "새로 계산해 덮어쓰기", bypass: "사용 안 함" };
export const MODE_LABELS = { rag: "검색한 문맥으로 답변", llm_only: "검색 없이 답변", gold_context: "지정한 쪽으로 답변" };

/** 파이프라인 설정의 칸 (편집기·설정 경로·작업 설정 요약) */
const LEGACY_PART_LABELS = {
  parse: "파싱", chunking: "청킹", indexes: "인덱스", query: "질문 처리", retrieval: "검색", post: "후처리",
  context: "문맥 구성", prompt: "프롬프트", generation: "답변 생성", validation: "검증",
};

export const PART_LABELS = Object.fromEntries(Object.keys(LEGACY_PART_LABELS).map(key => [key, glossary(key)?.plain || LEGACY_PART_LABELS[key]]));

/** 단계별로 만들기과 저장한 단계 설정의 단계 */
const LEGACY_STAGE_SETTINGS = {
  parse: PART_LABELS.parse, chunking: PART_LABELS.chunking, embed: STAGE_LABELS.embedding, retrieval: PART_LABELS.retrieval,
  answer: "답변", query: PART_LABELS.query, query_embedding: STAGE_LABELS.query_embedding,
  dense: STAGE_LABELS.dense_retrieval, bm25: STAGE_LABELS.bm25_retrieval, fusion: STAGE_LABELS.rrf_fusion,
  rerank: STAGE_LABELS.reranking, context: PART_LABELS.context, prompt: STAGE_LABELS.prompt_construction,
  generation: PART_LABELS.generation, validation: STAGE_LABELS.citation_validation,
};

/** 데이터 실험 화면(PDF·청킹·임베딩·검색 버전)의 단계 */
const LEGACY_LAB_STAGES = {
  pdf: STAGE_LABELS.pdf_parsing, chunking: STAGE_LABELS.chunking, embedding: STAGE_LABELS.embedding,
  retrieval: PART_LABELS.retrieval, index: "공유 인덱스",
};

export const STAGE_SETTING_LABELS = Object.fromEntries(Object.keys(LEGACY_STAGE_SETTINGS).map(key => [key, plain(key)]));
export const LAB_STAGE_LABELS = Object.fromEntries(Object.keys(LEGACY_LAB_STAGES).map(key => [key, glossary(key)?.plain || LEGACY_LAB_STAGES[key]]));

export const statusLabel = (code) => STATUS_LABELS[code] || code;
export const methodLabel = (code) => METHOD_LABELS[code] || code;

export function statusClass(status) {
  if (["ok", "done", "valid", "ready", "success"].includes(status)) return "tag-ok";
  if (["error", "failed", "invalid_citation", "page_mismatch", "invalid"].includes(status)) return "tag-err";
  if (status === "cancelled") return "tag-idle";
  return "tag-warn";
}

/** 'coarse/dense_retrieval:toc' → 'coarse · 벡터 검색 (toc)', 'reranking#2' → '재정렬 2'.
 *  opLabel(이름) 은 STAGE_LABELS 에 없는 새 연산자의 라벨을 연산자 목록에서 찾는다. */
export function stageLabel(code, opLabel = null) {
  if (!code) return "";
  if (glossary(code)) return plain(code);
  if (STAGE_LABELS[code]) return STAGE_LABELS[code];
  const [prefix, rest] = code.includes("/") ? code.split(/\/(.*)/s) : [null, code];
  const [baseRep, nth] = rest.split("#");
  const [base, sub] = baseRep.split(":");
  const label = `${glossary(base)?.plain || STAGE_LABELS[base] || opLabel?.(base) || base}${sub ? ` (${sub})` : ""}${nth ? ` ${nth}` : ""}`;
  return prefix ? `${prefix} · ${label}` : label;
}

/** 단계 이름 → 종류: 'fine/dense_retrieval:chunk' → 'dense_retrieval' */
export const stageKind = (code) => (code || "").split("/").pop().split(/[:#]/)[0];

/** 검색 단계 요약: 'coarse: 벡터 → fine: 벡터+BM25 (rrf)' */
export function retrievalLabel(cfg) {
  if (!cfg?.retrieval) return null;
  const many = cfg.retrieval.length > 1;
  return cfg.retrieval.map((st) => `${many ? `${st.name}: ` : ""}${st.retrievers.map((r) => methodLabel(r.op)).join("+")}`
    + `${st.fuse ? ` (${st.fuse.op})` : ""}`).join(" → ");
}

export function postLabel(cfg) {
  if (!Array.isArray(cfg?.post)) return null;
  return cfg.post.length ? cfg.post.map((s) => stageLabel(s.op === "rerank" ? "reranking" : s.op)).join(" → ") : "없음";
}

/** 답변 생성 설정 {op, params} 또는 실행 결과 {provider, model} → 'Mock' / 모델 이름 */
export function llmLabel(gen) {
  if (!gen) return "-";
  if ((gen.op || gen.provider) === "mock") return "Mock";
  return gen.params?.model || gen.model || gen.op || gen.provider;
}

/** 인덱스 한 줄 이름: 'split_sections+… 600/100 · e5-small' (계층형이면 '계층 parent⊃child …').
 *  같은 설정의 인덱스가 여럿이면 만든 시각을 붙여 구분한다. */
export function indexLabel(index, all = []) {
  if (!index) return "-";
  const pipeline = index.pipeline;
  const levels = pipeline?.chunking?.levels;
  if (!levels?.length) return "준비한 검색 색인";
  const last = levels[levels.length - 1].steps.slice(-1)[0]?.params || {};
  const embedder = pipeline.indexes?.find((ix) => ix.embedder)?.embedder;
  const model = embedder?.params?.model || embedder?.op;
  const models = { 'text-embedding-3-small':'OpenAI 소형 변환 모델', 'text-embedding-3-large':'OpenAI 대형 변환 모델', hash:'연습용 변환 모델' };
  const base = [`조각 ${last.size ? `${last.size}자` : '기본 크기'}`, embedder ? models[model] || shortModel(model) : '단어로만 찾기',
    pipeline.indexes?.length > 1 ? `색인 ${pipeline.indexes.length}개` : null].filter(Boolean).join(', ');
  const twins = all.filter((other) => other !== index && JSON.stringify(other.pipeline) === JSON.stringify(pipeline));
  return twins.length ? `${base} (${fmtTime(index.created_at)})` : base;
}

const PATH_WORDS = {
  ...PART_LABELS, retrievers: "검색기", fuse: "융합",
  represent: "색인 텍스트", embedder: "임베딩", top_k: "Top-K", scope: "범위", use_model_filter: "모델명 필터",
  mode: "생성 모드", within: "자를 범위", level: "계층", skip_front_matter: "표지·목차 빼기", size: "크기", overlap: "겹침",
  model: "모델", op: "연산자",
};

/** 설정 경로 'retrieval.fine.retrievers.0:dense.params.top_k' → '검색 · fine · 검색기 · dense · Top-K' */
function fieldPathLabel(path) {
  return path.split(".").filter((seg) => !["levels", "steps", "params"].includes(seg))
    .map((seg) => (seg.includes(":") ? seg.split(":")[1] : (PATH_WORDS[seg] || seg))).join(" · ");
}

function formatValue(value) {
  if (typeof value === "boolean") return value ? "켬" : "끔";
  if (value === null || value === undefined || value === "") return "없음";
  if (Array.isArray(value)) return value.length ? value.join(" → ") : "없음";
  return typeof value === "string" && value.includes("/") ? shortModel(value) : String(value);
}

/** 실험의 changed_fields {경로: [이전, 이후]} → ["검색 · search · 검색기: dense → bm25"] */
export function changedFieldLines(changed) {
  if (!changed || typeof changed !== "object") return [];
  return Object.entries(changed).map(([field, [from, to]]) => `${fieldPathLabel(field)}: ${formatValue(from)} → ${formatValue(to)}`);
}
