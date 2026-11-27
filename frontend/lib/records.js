/** 실험 기록(record) 화면이 함께 쓰는 이름표와 숫자 표시. docs/agent-platform.md */

/** 목록·비교에서 먼저 보이는 지표. higher: 클수록 좋은지 (false = 작을수록 좋음) */
export const METRICS = [
  { key: "hit@5", label: "Hit@5", higher: true, ratio: true },
  { key: "mrr@10", label: "MRR@10", higher: true, ratio: true },
  { key: "recall@10", label: "Recall@10", higher: true, ratio: true },
  { key: "page_ndcg@10", label: "Page nDCG@10", higher: true, ratio: true },
  { key: "context_evidence_complete_rate", label: "근거 완비", higher: true, ratio: true },
  { key: "citation_valid_rate", label: "인용 유효", higher: true, ratio: true },
  { key: "unsupported_answer_rate", label: "근거 없는 답", higher: false, ratio: true },
  { key: "abstention_on_answerable_rate", label: "답할 수 있는데 거절", higher: false, ratio: true },
  { key: "latency_p50_ms", label: "지연 P50", higher: false, unit: "ms" },
  { key: "cost_avg_usd", label: "문항당 비용", higher: false, unit: "$" },
];
const LOWER_IS_BETTER = /latency|warmup|cost|tokens|error|unsupported|mismatch|abstention|abstain/;
const metricOf = (key) => METRICS.find((m) => m.key === key)
  || { key, label: key, higher: !LOWER_IS_BETTER.test(key), unit: /_ms(_|$)/.test(key) ? "ms" : undefined,
    ratio: /(rate|hit|recall|mrr|ndcg|accuracy|coverage)/.test(key) && !key.startsWith("n_") };
/** 실행마다 흔들리는 값 (비교 표에서 머리 지표 외에는 숨긴다) */
export const volatileMetric = (key) => /latency|warmup|cache/.test(key);

export function fmtMetric(key, value) {
  if (value === null || value === undefined || value === "") return "–";
  const meta = metricOf(key);
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  if (meta.unit === "ms") return `${Math.round(n).toLocaleString("ko")} ms`;
  if (meta.unit === "$") return `$${n.toFixed(4)}`;
  if (meta.ratio) return n.toFixed(3);
  return n.toLocaleString("ko", { maximumFractionDigits: 3 });
}

/** 개선이면 "up", 악화면 "down", 같거나 비교 불가면 "" */
export function deltaDirection(key, delta) {
  if (!Number.isFinite(Number(delta)) || Number(delta) === 0) return "";
  const better = metricOf(key).higher ? delta > 0 : delta < 0;
  return better ? "up" : "down";
}

export function fmtDelta(key, delta) {
  if (delta === null || delta === undefined) return "";
  const n = Number(delta);
  if (!Number.isFinite(n) || n === 0) return "±0";
  const meta = metricOf(key);
  const text = meta.unit === "ms" ? `${Math.round(Math.abs(n))} ms` : meta.unit === "$" ? `$${Math.abs(n).toFixed(4)}`
    : Math.abs(n) < 1 ? Math.abs(n).toFixed(3) : Math.abs(n).toLocaleString("ko");
  return `${n > 0 ? "+" : "−"}${text}`;
}

export const shortSha = (sha) => (sha ? sha.slice(0, 10) : "-");

export const recordHref = (id) => `/records?id=${encodeURIComponent(id)}`;

export const isEvaluation = record => record.kind === "evaluation";
export const resultType = record => isEvaluation(record) ? "평가 실험"
  : record.origin?.kind === "web_experiment_published" ? "분석 보고서" : "이전 자료";
