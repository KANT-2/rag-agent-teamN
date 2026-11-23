import { methodLabel } from "./labels.js";
import { operatorIndex, partSummary, stepShort } from "./pipeline.js";

export const STAGE_SETTING_LABELS = {
  parse: "파싱", chunking: "청킹", embed: "임베딩", retrieval: "검색", answer: "답변",
  query: "질문 처리", query_embedding: "질문 임베딩", dense: "벡터 검색", bm25: "BM25 검색",
  fusion: "결과 합치기", rerank: "재정렬", context: "문맥 구성", prompt: "프롬프트 작성",
  generation: "답변 생성", validation: "인용 검증",
};
export const STAGE_SETTING_ROUTES = {
  parse: "#pdf", chunking: "#chunking", embed: "#embedding", retrieval: "#retrieval", answer: "#playground",
};

export function stageSettingSummary(stage, config, catalog) {
  if (!config) return "";
  const ops = operatorIndex(catalog);
  const step = (slot, value) => stepShort(ops, slot, value);
  if (stage === "chunking") return partSummary(ops, "chunking", { chunking: config });
  if (stage === "retrieval") return `${methodLabel(config.method)} · Top-K ${config.top_k}${config.rerank ? " · 재정렬" : ""}`;
  if (stage === "answer") return [step("generate", config.generation), step("context", config.context), step("prompt", config.prompt)].join(" · ");
  if (stage === "query_embedding") return [config.use_model_prefix ? "모델 접두어 사용" : "모델 접두어 제외",
    config.prefix ? `앞에 ‘${config.prefix}’` : null, config.suffix ? `뒤에 ‘${config.suffix}’` : null].filter(Boolean).join(" · ");
  if (stage === "query" || stage === "validation") {
    return (config.steps || []).map((value) => step(stage === "query" ? "query" : "validate", value)).join(" → ") || "사용 안 함";
  }
  if (stage === "dense" || stage === "bm25") return step("retrieve", config.step);
  if (stage === "rerank") return step("post", config.step);
  if (stage === "fusion") return `${step("fuse", config.step)} · 상위 ${config.top_k}개`;
  return step(stage === "generation" ? "generate" : stage, config);
}
