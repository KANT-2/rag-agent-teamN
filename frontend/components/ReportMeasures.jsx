import { fieldLabel } from "../lib/labels.js";
import { MetricLabel } from "./MetricLabel.jsx";
import { Table } from "./ui.jsx";

const format = value => value == null ? "—" : value.toLocaleString("ko", {maximumFractionDigits: 1});
const average = (sum, n) => n ? format(sum / n) : "—";

export function RawFields({ data }) {
  return <details className="data-group"><summary>원본 필드 {Object.keys(data).length}개</summary>
    <pre className="source-code reader-scroll">{JSON.stringify(data, null, 2)}</pre></details>;
}

export function ConditionMeasures({ rows, aggregate = false }) {
  return <Table className="condition-measures">
    <thead><tr><th>비교 조건</th><th className="num">근거 충족</th><th className="num">{aggregate && "평균 "}근거 수</th>
      <th className="num">{aggregate && "평균 "}입력 토큰</th></tr></thead>
    <tbody>{rows.map(r=><tr key={r.condition}><th scope="row">{fieldLabel(r.condition)}</th>
      <td className="num">{aggregate ? `${format(r.complete)} / ${format(r.scored)}문항` : r.complete == null ? "미평가" : r.complete ? "충족" : "부족"}</td>
      <td className="num">{aggregate ? average(r.sources, r.source_rows) : format(r.sources)}개</td>
      <td className="num">{aggregate ? average(r.tokens, r.token_rows) : format(r.tokens)}토큰</td>
    </tr>)}</tbody>
  </Table>;
}

export function ReportRow({ row }) {
  const conditions = Object.keys(row).filter(key => key.endsWith("_complete"))
    .map(key => key.slice(0, -"_complete".length)).filter(key => key + "_prompt_tokens" in row && key + "_sources" in row);
  if (!conditions.length) return null;
  const flags = ["scorable", "fixed_30", "diagnostic_49"].filter(key => key in row);
  return <div><code>{row.question_id || row.id}</code>
    <ConditionMeasures rows={conditions.map(key => ({condition:key, complete:row[key+"_complete"],
      sources:row[key+"_sources"], tokens:row[key+"_prompt_tokens"]}))}/>
    <dl className="material-facts">{flags.map(key=><div key={key}><dt><MetricLabel metric={key}/></dt>
      <dd>{typeof row[key] === "boolean" ? row[key] ? "예" : "아니오" : row[key] == null ? "해당 없음" : fieldLabel(String(row[key]))}</dd></div>)}</dl>
    <RawFields data={row}/>
  </div>;
}
