/** 실행마다 흔들리는 값 (비교 표에서 머리 지표 외에는 숨긴다) */
export const volatileMetric = (key) => /latency|warmup|cache/.test(key);

export const recordHref = (id) => `/records?id=${encodeURIComponent(id)}`;

export const isEvaluation = record => record.kind === "evaluation";
export const resultType = record => isEvaluation(record) ? "평가 실험"
  : record.origin?.kind === "web_experiment_published" ? "분석 보고서" : "이전 자료";
