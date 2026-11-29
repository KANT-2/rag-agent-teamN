import { Button, Empty, Table, Tag } from "./ui.jsx";
import { Fragment, useState } from "react";
import { formatValue } from "../lib/format.js";
import { fieldLabel } from "../lib/labels.js";

const isIdentifier = key => /^(?:id|commit|sha|sha256|index_version)$|_(?:id|commit|sha|sha256|hash)$/.test(key);

export function ExpandableText({ text = "", length = 500, className = "", monospace = false }) {
  const Value = monospace ? "code" : "span";
  const [open, setOpen] = useState(false);
  const value = String(text || "");
  return <div className={`readable-text ${className}`}><Value>{open ? value : value.slice(0, length)}{!open && value.length > length ? "…" : ""}</Value>
    {value.length > length && <button className="text-action" type="button" onClick={() => setOpen(!open)}>{open ? "접기" : "전체 읽기"}</button>}</div>;
}

export function DataTable({ rows = [], columns }) {
  const [shown, setShown] = useState(10);
  if (!rows.length) return <Empty>저장된 항목이 없습니다.</Empty>;
  const objectRows = rows.filter(v => v && typeof v === "object" && !Array.isArray(v));
  const keys = columns || [...new Set(objectRows.slice(0, 8).flatMap(Object.keys))]
    .filter(key => objectRows.some(r => r[key] !== undefined && typeof r[key] !== "object"))
    .filter(key => !["trace_id", "run_id", "record_id", "config_hash", "attempt_id"].includes(key)).slice(0, 6);
  const numericKeys = new Set(keys.filter(key => {
    const values = objectRows.map(row => row[key]).filter(value => value != null);
    return values.length && values.every(value => typeof value === "number");
  }));
  if (!keys.length) return <div className="data-sections">{rows.slice(0, shown).map((row, i) => <StructuredData key={i} data={row} depth={1} />)}
    {rows.length > shown && <Button onClick={() => setShown(shown + 20)}>다음 항목 보기</Button>}</div>;
  return <><Table><thead><tr>{keys.map(key => <th key={key} className={numericKeys.has(key) ? "num" : undefined}>{fieldLabel(key)}</th>)}<th><span className="sr-only">상세 내용</span></th></tr></thead>
    <tbody>{objectRows.slice(0, shown).map((row, index) => <Fragment key={index}><tr>{keys.map(key => <td key={key} className={numericKeys.has(key) ? "num" : undefined}><ExpandableText monospace={isIdentifier(key)} text={formatValue(row[key], key)} length={160} /></td>)}
      <td><details className="cell-details"><summary>상세</summary><StructuredData data={row} depth={1} /></details></td></tr></Fragment>)}</tbody></Table>
    {objectRows.length > shown && <Button size="small" onClick={() => setShown(shown + 20)}>항목 더 보기 ({objectRows.length - shown})</Button>}</>;
}

export function StructuredData({ data, depth = 0, primary = false }) {
  if (data === null || data === undefined) return <span className="muted">저장된 값 없음</span>;
  if (typeof data !== "object") return <ExpandableText text={formatValue(data)} />;
  if (Array.isArray(data)) {
    if (!data.length) return <span className="muted">없음</span>;
    if (data.every(v => typeof v !== "object" || v === null)) return <div className="value-tags">{data.map((v, i) => <Tag key={i}>{formatValue(v)}</Tag>)}</div>;
    return <DataTable rows={data} />;
  }
  const entries = Object.entries(data).filter(([key, value]) => value !== null && value !== "" && !(Array.isArray(value) && !value.length));
  const scalar = entries.filter(([, value]) => typeof value !== "object");
  const complex = entries.filter(([, value]) => typeof value === "object");
  return <div className="structured-data">
    {scalar.length > 0 && <dl className="property-list">{scalar.map(([key, value]) => <div key={key}><dt>{fieldLabel(key)}</dt><dd><ExpandableText monospace={isIdentifier(key)} text={formatValue(value, key)} length={500} /></dd></div>)}</dl>}
    {complex.map(([key, value]) => <details className="data-group" key={key} open={primary && depth===0 && ['results','rows','candidates','query','answer','retrieved'].includes(key)}>
      <summary>{fieldLabel(key)}{Array.isArray(value) && <Tag>{value.length}</Tag>}</summary>
      <StructuredData data={value} depth={depth + 1} />
    </details>)}
  </div>;
}

function Inline({ text, renderInline = value => value }) {
  return String(text).split(/(\[[^\]]+\]\(https?:\/\/[^\s)]+\)|\*\*[^*]+\*\*|`[^`]+`)/g).map((part,i)=>{
    const link=part.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
    if(link)return <a key={i} href={link[2]} target="_blank" rel="noreferrer">{link[1]}</a>;
    if(part.startsWith('**'))return <strong key={i}>{renderInline(part.slice(2,-2))}</strong>;
    if(part.startsWith('`'))return <code key={i}>{part.slice(1,-1)}</code>;
    return renderInline(part);
  });
}
export function DocumentText({ text = "", renderInline }) {
  const lines = String(text).split("\n");
  const blocks = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) continue;
    if (line.startsWith("```")) {
      const code = []; const language = line.slice(3).trim();
      while (++i < lines.length && !lines[i].startsWith("```")) code.push(lines[i]);
      if (language === "json") { try { blocks.push(<StructuredData key={i} data={JSON.parse(code.join("\n"))} />); continue; } catch {} }
      blocks.push(<pre className="source-code" key={i}>{code.join("\n")}</pre>); continue;
    }
    if (line.startsWith("|")) {
      const table = [line]; while (i + 1 < lines.length && lines[i + 1].startsWith("|")) table.push(lines[++i]);
      const rows = table.filter(l => !/^\|[\s|:\-]+\|?$/.test(l)).map(l => l.replace(/^\||\|$/g, "").split("|").map(s => s.trim()));
      const [header, ...body] = rows;
      if (!header) continue;
      const numeric = header.map((_, column) => {
        const values = body.map(row => row[column]).filter(Boolean);
        return values.length > 0 && values.every(value => /^[+−±-]?[$₩]?[\d,.]+(?:%p?|\s*ms)?$/.test(value));
      });
      blocks.push(<Table className="document-table" key={i}>
        <thead><tr>{header.map((cell, k) => <th key={k} className={numeric[k] ? "num" : undefined}><Inline renderInline={renderInline} text={cell}/></th>)}</tr></thead>
        <tbody>{body.map((row, j) => <tr key={j}>{row.map((cell, k) => <td key={k} className={numeric[k] ? "num" : undefined}><Inline renderInline={renderInline} text={cell}/></td>)}</tr>)}</tbody>
      </Table>);
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)/);
    if (heading) { const Tag = heading[1].length <= 2 ? "h3" : "h4"; blocks.push(<Tag key={i}><Inline renderInline={renderInline} text={heading[2]} /></Tag>); continue; }
    if (/^[-*]\s/.test(line)) { const items = [line.slice(2)]; while (i + 1 < lines.length && /^[-*]\s/.test(lines[i + 1])) items.push(lines[++i].slice(2)); blocks.push(<ul key={i}>{items.map((s, j) => <li key={j}><Inline renderInline={renderInline} text={s} /></li>)}</ul>); continue; }
    blocks.push(<p key={i}><Inline renderInline={renderInline} text={line} /></p>);
  }
  return <div className="document-text">{blocks}</div>;
}

const PIPELINE = [
  ["문서 파싱", c => [c.parse]], ["청킹", c => [c.chunking?.stream, ...(c.chunking?.levels || []).flatMap(l => l.steps || [])]],
  ["임베딩", c => (c.indexes || []).map(i => i.embedder)], ["질문 처리", c => c.query || []],
  ["검색", c => (Array.isArray(c.retrieval) ? c.retrieval : Object.values(c.retrieval || {})).filter(r=>r && typeof r === "object").flatMap(r => [...(r.retrievers || []), r.fuse])],
  ["재정렬·후처리", c => c.post || []], ["근거 선택", c => [c.context]], ["프롬프트", c => [c.prompt]],
  ["답변 생성", c => [c.generation]], ["검증", c => c.validation || []],
];
export function PipelineView({ config }) {
  if (!config || !Object.keys(config).length) return <Empty>이 기록에는 파이프라인 설정이 없습니다.</Empty>;
  return <div className="pipeline-list">{PIPELINE.map(([label, read]) => {
    const steps = read(config).filter(Boolean);
    if (!steps.length) return null;
    return <div className="pipeline-step" key={label}><div className="pipeline-step-label">{label}</div><div className="pipeline-operators">{steps.map((step, i) =>
      <details key={i}><summary><strong>{step.op || step.name || label}</strong>{step.params?.model && <span>{step.params.model}</span>}<small>설정 보기</small></summary>
        <StructuredData data={step.params || step} />
      </details>)}</div></div>;
  })}</div>;
}
