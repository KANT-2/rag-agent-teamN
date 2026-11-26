import { methodLabel } from "./labels.js";
import { operatorIndex, partSummary, stepShort } from "./pipeline.js";

export const STAGE_SETTING_ROUTES = {
  parse: "/pdf", chunking: "/chunking", embed: "/embedding", retrieval: "/retrieval",
};

export function stageSettingSummary(stage, config, catalog) {
  if (!config) return "";
  const ops = operatorIndex(catalog);
  if (stage === "chunking") {
    const levels=config.levels || [];
    return levels.map((level,i)=>{const steps=level.steps || [], size=steps.find(step=>step.params?.size)?.params;
      const names=steps.filter(step=>!step.params?.size).map(step=>({split_sections:'절 경계',split_pages:'쪽 경계',split_model_blocks:'모델별 안내',structured:'제목과 표'}[step.op] || '본문'));
      return `${levels.length>1?`${i+1}번째 크기: `:''}${names.join('·') || '본문'}를 따라${size?` 약 ${size.size}자로 나누고 ${size.overlap || 0}자를 겹쳐요`:' 조각을 나눠요'}`;}).join(' · ');
  }
  if (stage === "retrieval") return `${methodLabel(config.method)} · 조각 ${config.top_k}개${config.rerank ? " · 다시 순위 매기기" : ""}`;
  if (stage === "answer") return [stepShort(ops, "generate", config.generation), stepShort(ops, "context", config.context), stepShort(ops, "prompt", config.prompt)].join(" · ");
  if (stage === "query_embedding") return [config.use_model_prefix ? "모델 접두어 사용" : "모델 접두어 제외",
    config.prefix ? `앞에 ‘${config.prefix}’` : null, config.suffix ? `뒤에 ‘${config.suffix}’` : null].filter(Boolean).join(" · ");
  if (stage === "query" || stage === "validation") {
    return (config.steps || []).map((value) => stepShort(ops, stage === "query" ? "query" : "validate", value)).join(" → ") || "사용 안 함";
  }
  if (stage === "dense" || stage === "bm25") return stepShort(ops, "retrieve", config.step);
  if (stage === "rerank") return stepShort(ops, "post", config.step);
  if (stage === "fusion") return `${stepShort(ops, "fuse", config.step)} · 상위 ${config.top_k}개`;
  return stepShort(ops, stage === "generation" ? "generate" : stage, config);
}
