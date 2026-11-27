import { Fragment, useState } from "react";
import { creatorLabel } from "../lib/format.js";

export const LABELS = {
  collection:"벡터 저장소", vector_dim:"벡터 차원", vector_norm:"벡터 크기 (L2)", filter:"검색 조건", scope:"검색 범위", included:"포함한 근거", excluded:"제외한 근거",
  index:"검색 인덱스", exact:"정확 검색 사용", rrf_k:"순위 결합 상수", similarity_threshold:"유사도 하한", min_results:"최소 결과 수", max_groups:"최대 근거 묶음", max_extra_chars:"추가 문자 한도", compact_level:"기본 청크 계층", group_level:"근거 묶음 계층", first_stage_floor:"초기 검색 최소 순위",
  index_version:"벡터 캐시 ID", pdfs:"입력 문서", chunks:"청크", vectors:"벡터", index_cache:"벡터 캐시 사용", rebuilt:"재생성", levels:"청크 계층", request:"검색 요청", query_vector:"질문 벡터", retrieved:"검색 근거", query:"검색 질문", filters:"검색 조건",
  question: "질문", answer: "답변", final_answer: "최종 답변", reference_answer: "참고 답변", text: "본문",
  source_file: "문서", pdf_page: "PDF 쪽", pdf_pages: "PDF 쪽", printed_page: "인쇄 쪽", printed_pages: "인쇄 쪽",
  section_title: "섹션", section_path: "문서 경로", chunk_id: "청크", document_id: "문서 ID", rank: "순위", score: "점수",
  stage: "단계", operator: "연산자", status: "상태", duration_ms: "실행 시간 (ms)", total_ms: "전체 시간 (ms)",
  input: "입력", output: "출력", config: "설정", params: "매개변수", summary: "요약", results: "결과", rows: "결과 항목",
  count: "개수", n_cases: "문항 수", n_questions: "문항 수", chunk_count: "청크 수", token_count: "토큰 수", page_count: "쪽 수",
  applicable_models: "적용 모델", model_scope_basis: "모델 범위", level: "청크 계층", parent_id: "상위 청크", method: "처리 방법",
  char_start: "원문 시작 위치", char_end: "원문 끝 위치", vector_row: "벡터 행", embedding_dim: "임베딩 차원",
  hypothesis: "가설", conclusion: "결론", expected_result: "예상 결과", observed_result: "관찰 결과",
  falsification_criteria: "반증 기준", unexpected: "예상과 다른 점", decision_rationale: "판단 근거", next_plan: "다음 실험",
  verdict: "결과 판단", decision: "채택 판단", causes: "원인", evidence: "근거", limitations: "한계", notes: "메모",
  before: "변경 전", after: "변경 후", delta: "차이", complete: "근거 충족", partial: "일부 충족", missing: "근거 누락",
  model: "모델", top_k: "후보 수", max_tokens: "토큰 한도", overlap: "겹침", size: "청크 크기",
  normalize: "정규화", weight: "가중치", tokenizer: "토크나이저", dim: "차원", batch_size: "배치 크기", enabled: "사용 여부",
  extract_tables: "표 추출", strip_breadcrumb: "탐색 경로 제거", extract_links: "링크 추출", extract_images: "이미지 추출", section_path_policy: "문서 경로 기준",
  base_parser: "기본 파서", missing_pages: "누락 페이지 처리", unmatched_files: "미일치 문서 처리", overlap_chars: "겹침 문자 수", max_chars: "최대 문자 수", min_chars: "최소 문자 수",
  owner: "작성자", created_by: "작성자", activated_by: "제출자", finished_by: "종료자", updated_by: "수정자",
  created_at: "생성 시각", updated_at: "수정 시각", started_at: "시작 시각", completed_at: "완료 시각",
  source: "출처", pages: "쪽", documents: "문서", errors: "오류", error: "오류", validation: "검증", metrics: "지표",
  hit: "적중", hit_rate: "적중률", recall: "재현율", precision: "정밀도", accuracy: "정확도", coverage: "근거 포함률",
};
export const fieldLabel = key => LABELS[key] || key.replace(/_/g, " ");
const identities = new Set(["owner", "created_by", "updated_by", "activated_by", "finished_by"]);
export function formatValue(value, key = "") {
  if (value === null || value === undefined || value === "") return "—";
  if (identities.has(key) && typeof value === "string") return creatorLabel(value);
  if (['status','decision','verdict'].includes(key)) return ({hold:'보류',adopt:'채택',reject:'기각',partial:'일부 개선',ok:'완료',done:'완료',failed:'실패',inconclusive:'추가 확인'}[value]||value);
  if (['missing_pages','unmatched_files'].includes(key)) return ({error:'누락되면 실행 중단',keep:'원래 결과 유지',skip:'건너뛰기'}[value]||value);
  if (key==='section_path_policy') return ({source:'문서에 기록된 경로 사용',infer:'본문에서 추정'}[value]||value);
  if (typeof value === "boolean") return value ? "예" : "아니오";
  if (typeof value === "number") return value.toLocaleString("ko", { maximumFractionDigits: 5 });
  if (Array.isArray(value) && value.every(v => typeof v !== "object")) return value.join(", ");
  return String(value);
}

export function ExpandableText({ text = "", length = 500, className = "" }) {
  const [open, setOpen] = useState(false);
  const value = String(text || "");
  return <div className={`readable-text ${className}`}><span>{open ? value : value.slice(0, length)}{!open && value.length > length ? "…" : ""}</span>
    {value.length > length && <button className="text-action" type="button" onClick={() => setOpen(!open)}>{open ? "접기" : "전체 읽기"}</button>}</div>;
}

export function DataTable({ rows = [], columns }) {
  const [shown, setShown] = useState(10);
  if (!rows.length) return <p className="muted">저장된 항목이 없습니다.</p>;
  const objectRows = rows.filter(v => v && typeof v === "object" && !Array.isArray(v));
  const keys = columns || [...new Set(objectRows.slice(0, 8).flatMap(Object.keys))]
    .filter(key => objectRows.some(r => r[key] !== undefined && typeof r[key] !== "object"))
    .filter(key => !["trace_id", "run_id", "record_id", "config_hash", "attempt_id"].includes(key)).slice(0, 6);
  if (!keys.length) return <div className="data-sections">{rows.slice(0, shown).map((row, i) => <StructuredData key={i} data={row} depth={1} />)}
    {rows.length > shown && <button className="btn" onClick={() => setShown(shown + 20)}>다음 항목 보기</button>}</div>;
  return <><div className="table-scroll"><table className="result-table"><thead><tr>{keys.map(key => <th key={key}>{fieldLabel(key)}</th>)}<th><span className="sr-only">상세 내용</span></th></tr></thead>
    <tbody>{objectRows.slice(0, shown).map((row, index) => <Fragment key={index}><tr>{keys.map(key => <td key={key}><ExpandableText text={formatValue(row[key], key)} length={160} /></td>)}
      <td><details className="cell-details"><summary>상세</summary><StructuredData data={row} depth={1} /></details></td></tr></Fragment>)}</tbody></table></div>
    {objectRows.length > shown && <button className="btn btn-sm" onClick={() => setShown(shown + 20)}>항목 더 보기 ({objectRows.length - shown})</button>}</>;
}

export function StructuredData({ data, depth = 0, primary = false }) {
  if (data === null || data === undefined) return <span className="muted">저장된 값 없음</span>;
  if (typeof data !== "object") return <ExpandableText text={formatValue(data)} />;
  if (Array.isArray(data)) {
    if (!data.length) return <span className="muted">없음</span>;
    if (data.every(v => typeof v !== "object" || v === null)) return <div className="value-tags">{data.map((v, i) => <span key={i}>{formatValue(v)}</span>)}</div>;
    return <DataTable rows={data} />;
  }
  const entries = Object.entries(data).filter(([key, value]) => value !== null && value !== "" && !(Array.isArray(value) && !value.length));
  const scalar = entries.filter(([, value]) => typeof value !== "object");
  const complex = entries.filter(([, value]) => typeof value === "object");
  return <div className="structured-data">
    {scalar.length > 0 && <dl className="property-list">{scalar.map(([key, value]) => <div key={key}><dt>{fieldLabel(key)}</dt><dd><ExpandableText text={formatValue(value, key)} length={500} /></dd></div>)}</dl>}
    {complex.map(([key, value]) => <details className="data-group" key={key} open={primary && depth===0 && ['results','rows','candidates','query','answer','retrieved'].includes(key)}>
      <summary>{fieldLabel(key)}{Array.isArray(value) && <span className="count-badge">{value.length}</span>}</summary>
      <StructuredData data={value} depth={depth + 1} />
    </details>)}
  </div>;
}

function Inline({ text }) {
  return String(text).split(/(\[[^\]]+\]\(https?:\/\/[^\s)]+\)|\*\*[^*]+\*\*|`[^`]+`)/g).map((part,i)=>{
    const link=part.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
    if(link)return <a key={i} href={link[2]} target="_blank" rel="noreferrer">{link[1]}</a>;
    if(part.startsWith('**'))return <strong key={i}>{part.slice(2,-2)}</strong>;
    if(part.startsWith('`'))return <code key={i}>{part.slice(1,-1)}</code>;
    return part;
  });
}
export function DocumentText({ text = "" }) {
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
      blocks.push(<div className="table-scroll" key={i}><table className="document-table"><tbody>{rows.map((row, j) => <tr key={j}>{row.map((cell, k) => j === 0 ? <th key={k}><Inline text={cell} /></th> : <td key={k}><Inline text={cell} /></td>)}</tr>)}</tbody></table></div>); continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)/);
    if (heading) { const Tag = heading[1].length <= 2 ? "h3" : "h4"; blocks.push(<Tag key={i}><Inline text={heading[2]} /></Tag>); continue; }
    if (/^[-*]\s/.test(line)) { const items = [line.slice(2)]; while (i + 1 < lines.length && /^[-*]\s/.test(lines[i + 1])) items.push(lines[++i].slice(2)); blocks.push(<ul key={i}>{items.map((s, j) => <li key={j}><Inline text={s} /></li>)}</ul>); continue; }
    blocks.push(<p key={i}><Inline text={line} /></p>);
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
  if (!config || !Object.keys(config).length) return <p className="empty-state">이 기록에는 파이프라인 설정이 없습니다.</p>;
  return <div className="pipeline-list">{PIPELINE.map(([label, read]) => {
    const steps = read(config).filter(Boolean);
    if (!steps.length) return null;
    return <div className="pipeline-step" key={label}><div className="pipeline-step-label">{label}</div><div className="pipeline-operators">{steps.map((step, i) =>
      <details key={i}><summary><strong>{step.op || step.name || label}</strong>{step.params?.model && <span>{step.params.model}</span>}<small>설정 보기</small></summary>
        <StructuredData data={step.params || step} />
      </details>)}</div></div>;
  })}</div>;
}
