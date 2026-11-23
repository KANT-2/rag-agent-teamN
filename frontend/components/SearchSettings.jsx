import { indexLabel } from "../lib/labels.js";

export const DEFAULT_SEARCH = { method: "dense", top_k: 10, model_filter: true, rerank: false };

export function IndexSelect({ id, items, value, onChange, required = false }) {
  return <select id={id} value={value} required={required} onChange={(event) => onChange(event.target.value)}>
    {!items.length && <option value="">준비된 인덱스 없음</option>}
    {items.map((item) => <option key={item.index_version} value={item.index_version}>{indexLabel(item, items)}</option>)}
  </select>;
}

export function SearchFields({ prefix, value, onChange, disabled = false, dense = true }) {
  const update = (key, next) => onChange({ ...value, [key]: next });
  return <>
    <label>방식<select id={`${prefix}-method`} disabled={disabled} value={value.method} onChange={(e) => update("method", e.target.value)}>
      {value.method === "custom" && <option value="custom">기준 설정 유지</option>}
      <option value="dense" disabled={!dense}>벡터 (Dense)</option><option value="bm25">BM25</option>
      <option value="hybrid" disabled={!dense}>하이브리드 (RRF)</option>
    </select></label>
    <label className="narrow">Top-K<input id={`${prefix}-topk`} disabled={disabled} type="number" min="1" max="500" value={value.top_k}
      onChange={(e) => update("top_k", e.target.valueAsNumber || "")} required /></label>
    <label className="checkbox-label"><input id={`${prefix}-model-filter`} disabled={disabled} type="checkbox" checked={value.model_filter}
      onChange={(e) => update("model_filter", e.target.checked)} /> 모델명 필터</label>
    <label className="checkbox-label"><input id={`${prefix}-rerank`} disabled={disabled} type="checkbox" checked={value.rerank}
      onChange={(e) => update("rerank", e.target.checked)} /> Rerank</label>
  </>;
}

export function quickSearch(config) {
  const last = config.retrieval.at(-1);
  const names = last?.retrievers.map((step) => step.op).sort().join("+");
  const rerank = config.post.find((step) => step.op === "rerank");
  return {
    method: { dense: "dense", bm25: "bm25", "bm25+dense": "hybrid" }[names] || "custom",
    top_k: rerank?.params?.top_k || last?.top_k || 10,
    model_filter: last?.use_model_filter !== false,
    rerank: Boolean(rerank),
  };
}

export const supportsDense = (index) => !index?.pipeline?.indexes || index.pipeline.indexes.some((item) => Boolean(item.embedder));
