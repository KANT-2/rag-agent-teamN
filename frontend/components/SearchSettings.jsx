import { Term } from "./Glossary.jsx";
import { plain } from "../lib/glossary.js";
import { Checkbox, Field, Select, TextInput } from "./form.jsx";
export function SearchFields({ prefix, value, onChange, disabled = false, dense = true }) {
  const update = (key, next) => onChange({ ...value, [key]: next });
  return <>
    <Field label="방식"><Select id={`${prefix}-method`} disabled={disabled} value={value.method} onChange={(e) => update("method", e.target.value)}>
      {value.method === "custom" && <option value="custom">기준 설정 유지</option>}
      <option value="dense" disabled={!dense}>{plain("dense")}</option><option value="bm25">{plain("bm25")}</option>
      <option value="hybrid" disabled={!dense}>뜻과 단어로 함께 찾기</option>
    </Select></Field>
    <Field label={<Term name="top_k" />} width="narrow"><TextInput id={`${prefix}-topk`} disabled={disabled} type="number" min="1" max="500" value={value.top_k}
      onChange={(e) => update("top_k", e.target.valueAsNumber || "")} required /></Field>
    <p className="note">조각 수는 1~500개, 추천값은 10개예요. 많을수록 빠뜨리는 게 줄지만 느려져요.</p>
    <details className="details-block"><summary>고급 설정</summary>
    <Checkbox id={`${prefix}-model-filter`} disabled={disabled} checked={value.model_filter} onChange={(e) => update("model_filter", e.target.checked)}> 모델명 필터</Checkbox>
    <Checkbox id={`${prefix}-rerank`} disabled={disabled} checked={value.rerank} onChange={(e) => update("rerank", e.target.checked)}> <Term name="rerank" /></Checkbox></details>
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
