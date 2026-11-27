import { glossary, plain } from "./glossary.js";
/** 내부 코드 → 화면 이름. 코드와 ID 는 화면에 그대로 쓰지 않고, 필요하면 툴팁(data-tip)으로만 보여 준다. */
import { fmtTime, shortModel } from "./format.js";

/** Trace 단계 이름 (연산자의 trace_name 포함) */
const STAGE_LABELS = {
  rag_pipeline: "전체 흐름", workbench_step: "단계 실행", index_text: "검색에 쓸 글",
  expand_parent: "큰 조각까지 함께 보기", expand_section: "같은 절까지 함께 보기", expand_neighbors: "앞뒤 조각 함께 보기",
  mmr: "비슷한 조각 줄이기", rerank_rrf: "크로스 인코더와 1차 검색 순위 결합",
  limit: "앞의 조각만 남기기", min_score: "점수가 낮은 조각 빼기",
};

const STATUS_LABELS = {
  ok: "정상", error: "오류", running: "실행 중", done: "완료", failed: "실패", queued: "대기", created: "생성됨",
  ready: "준비됨", building: "빌드 중", cancelled: "취소됨",
  valid: "인용 정상", no_citation: "인용 없음", invalid_citation: "잘못된 인용", page_mismatch: "쪽 번호 불일치",
  model_mismatch: "다른 모델 근거", insufficient_evidence: "근거 부족", ambiguous_page: "인용 쪽 미확정",
};
const METHOD_LABELS = { dense: plain("dense"), bm25: plain("bm25"), hybrid: plain("hybrid"), rrf: plain("hybrid") };
export const JOB_KIND_LABELS = { remote_import:"원격 가져오기", work_step:"단계별 작업", data_version:"데이터 준비", run_experiment: plain("experiments"), build_index: plain("build_index"),
  build_submission_index: "공식 제출용 검색 색인 만들기" };
export const TRACE_TYPE_LABELS = { online: "질문에 답하기", offline: "검색 색인 만들기" };
export const BASIS_LABELS = { explicit: "본문에 모델 명시", document_default: "문서 기본 모델", unknown: "근거 없음" };
export const CACHE_STAGE_LABELS = Object.fromEntries(['pdf_parsing','embedding','index','query_embedding','retrieval','reranking','llm_generation','summary'].map(key => [key,plain(key)]));
export const CACHE_MODE_LABELS = { read_write: "읽고 쓰기", read: "읽기만", write: "새로 계산해 덮어쓰기", bypass: "사용 안 함" };
export const MODE_LABELS = { rag: "검색한 문맥으로 답변", llm_only: "검색 없이 답변", gold_context: "지정한 쪽으로 답변" };

/** 파이프라인 설정의 칸 (편집기, 설정 경로, 작업 설정 요약) */
export const PART_LABELS = Object.fromEntries(['parse','chunking','indexes','query','retrieval','post','context','prompt','generation','validation'].map(key => [key,plain(key)]));
export const STAGE_SETTING_LABELS = Object.fromEntries(['parse','chunking','embed','retrieval','answer','query','query_embedding','dense','bm25','fusion','rerank','context','prompt','generation','validation'].map(key => [key,plain(key)]));
export const LAB_STAGE_LABELS = Object.fromEntries(['pdf','chunking','embedding','retrieval','index'].map(key => [key,plain(key)]));

export const statusLabel = (code) => STATUS_LABELS[code] || code;
export const methodLabel = (code) => METHOD_LABELS[code] || code;

export function statusClass(status) {
  if (["ok", "done", "valid", "ready", "success"].includes(status)) return "tag-ok";
  if (["error", "failed", "invalid_citation", "page_mismatch", "invalid"].includes(status)) return "tag-err";
  if (status === "cancelled") return "tag-idle";
  return "tag-warn";
}

/** 'coarse/dense_retrieval:toc' → 'coarse  벡터 검색 (toc)', 'reranking#2' → '재정렬 2'.
 *  opLabel(이름) 은 STAGE_LABELS 에 없는 새 연산자의 라벨을 연산자 목록에서 찾는다. */
export function stageLabel(code, opLabel = null) {
  if (!code) return "";
  if (glossary(code)) return plain(code);
  if (STAGE_LABELS[code]) return STAGE_LABELS[code];
  const [prefix, rest] = code.includes("/") ? code.split(/\/(.*)/s) : [null, code];
  const [baseRep, nth] = rest.split("#");
  const [base, sub] = baseRep.split(":");
  const label = `${glossary(base)?.plain || STAGE_LABELS[base] || opLabel?.(base) || base}${sub ? ` (${sub})` : ""}${nth ? ` ${nth}` : ""}`;
  return prefix ? `${prefix}  ${label}` : label;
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

/** 인덱스 한 줄 이름: 'split_sections+… 600/100  e5-small' (계층형이면 '계층 parent⊃child …').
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
  represent: "색인 텍스트", embedder: "검색용 변환", top_k: "고를 조각 수", scope: "범위", use_model_filter: "모델명 필터",
  mode: "생성 모드", within: "자를 범위", level: "계층", skip_front_matter: "표지, 목차 빼기", size: "크기", overlap: "겹침",
  model: "모델", op: "처리 방식", lambda_mult: "관련도 비중", candidate_k: "먼저 고를 조각 수",
  temperature: "답변의 다양성", max_tokens: "최대 답변 길이", enabled: "사용 여부",
};

/** 설정 경로 'retrieval.fine.retrievers.0:dense.params.top_k' → '검색  fine  검색기  dense  Top-K' */
export function fieldPathLabel(path, catalog = null) {
  const parts = path.split('.');
  const op = parts.find(part => part.includes(':'))?.split(':')[1];
  const title = catalog?.operators?.find(item => item.name === op)?.schema?.properties?.[parts.at(-1)]?.title;
  return parts.filter(seg => !['levels','steps','params','search','retrievers'].includes(seg))
    .map((seg,i,filtered) => i === filtered.length-1 && title ? title : (() => {
      const key = seg.includes(':') ? seg.split(':')[1] : seg;
      return PATH_WORDS[key] || glossary(key)?.plain || key;
    })()).join(' / ');
}

function formatValue(value) {
  if (typeof value === "boolean") return value ? "켬" : "끔";
  if (value === null || value === undefined || value === "") return "없음";
  if (Array.isArray(value)) return value.length ? value.join(" → ") : "없음";
  return typeof value === "string" && value.includes("/") ? shortModel(value) : String(value);
}

/** 실험의 changed_fields {경로: [이전, 이후]} → ["검색  search  검색기: dense → bm25"] */
export function changedFieldLines(changed) {
  if (!changed || typeof changed !== "object") return [];
  return Object.entries(changed).map(([field, [from, to]]) => `${fieldPathLabel(field)}: ${formatValue(from)} → ${formatValue(to)}`);
}
