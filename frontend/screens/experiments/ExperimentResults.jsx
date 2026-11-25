import { useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { HBar, PairBar } from "../../components/charts.jsx";
import { ArtifactLink, PdfLink } from "../../components/previews.jsx";
import { Button, Empty, RankStrip, Row, Status, StatusTag, Track } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { fmtMs, fmtRatio, fmtShort, fmtTime } from "../../lib/format.js";
import { useAction } from "../../lib/hooks.js";
import { changedFieldLines, indexLabel, STAGE_SETTING_LABELS, stageLabel, statusLabel } from "../../lib/labels.js";
import { href } from "../../lib/router.js";

const QUALITY = [
  ["hit@1", "Hit@1"], ["hit@3", "Hit@3"], ["hit@5", "Hit@5"], ["hit@10", "Hit@10"],
  ["recall@5", "Recall@5"], ["recall@10", "Recall@10"], ["mrr@10", "MRR@10"], ["ndcg@5", "nDCG@5"],
  ["citation_valid_rate", "인용 유효율"], ["answer_accuracy", "답변 정확도"], ["unsupported_answer_rate", "근거 없는 답변", true],
];
const LATENCY = [["latency_p50_ms", "p50"], ["latency_avg_ms", "평균"], ["latency_p95_ms", "p95"]];
const CACHE_LABEL = "지연 시간에 캐시 적중이 섞여 있습니다. 순수 지연 시간은 캐시를 끄고 실행해야 나옵니다.";

function MetricBars({ metrics, a, b, time = false }) {
  const available = metrics.filter(([key]) => a[key] != null || b?.[key] != null);
  const max = time ? Math.max(1, ...available.flatMap(([key]) => [a[key] || 0, b?.[key] || 0])) : 1;
  const fmt = time ? fmtShort : fmtRatio;
  if (!available.length) return <Empty className="chart-empty">{time ? "기록 없음" : "아직 지표가 없습니다."}</Empty>;
  return <div className="hbars">{available.map(([key, label, lower]) => {
    if (!b) return <HBar key={key} label={label} value={a[key]} max={max} text={fmt(a[key])} />;
    const delta = a[key] == null || b[key] == null ? 0 : b[key] - a[key];
    return <PairBar key={key} label={label} a={a[key]} b={b[key]} max={max} fmt={fmt} extra={
      <span className={delta === 0 ? "faint" : ((time || lower) ? delta < 0 : delta > 0) ? "delta-up" : "delta-down"}>
        {fmt(b[key])} {delta > 0 ? "▲" : delta < 0 ? "▼" : ""}
      </span>} />;
  })}</div>;
}

function CacheSummary({ a, b }) {
  if (a.cache === undefined && a.cache_enabled === undefined) return null;
  const stages = Object.entries(a.cache || {});
  const count = (source) => Object.values(source?.cache || {}).reduce((n, entry) => n + (entry.hits || 0), 0);
  const hits = count(a);
  const saved = stages.reduce((sum, [, row]) => sum + (row.saved_ms || 0), 0);
  const cost = stages.reduce((sum, [, row]) => sum + (row.saved_cost || 0), 0);
  return <div id="exp-cache-summary" className="form-stack">
    <div className="block-head"><h3>캐시</h3><span className="small faint">{a.cache_enabled === false ? "캐시 끔"
      : `적중 ${hits}건 · 약 ${fmtShort(saved)} 절약${cost ? ` · $${cost.toFixed(4)} 절약` : ""}${b ? ` · 비교 실험: ${b.cache_enabled === false ? "캐시 끔" : `적중 ${count(b)}건`}` : ""}`}</span></div>
    <div className="hbars">{stages.map(([name, row]) => <HBar key={name} label={stageLabel(name)} value={row.hit_rate || 0} max={1}
      text={`${row.hits}/${row.lookups}`} tip={`약 ${fmtMs(row.saved_ms)} 절약`} />)}</div>
    {hits > 0 && <p className="notice">{CACHE_LABEL}</p>}
  </div>;
}

function ParsingBenchmarkSummary({ experiment, comparison }) {
  const a = experiment.summary || {};
  const meta = experiment.notes?.imported_benchmark || {};
  const b = comparison?.summary?.benchmark_kind === "parsing" ? comparison.summary : null;
  const pct = (s) => s?.parsing_cases ? (100 * (s.parsing_pass || 0) / s.parsing_cases).toFixed(1) + "%" : "N/A";
  const kinds = Object.entries(meta.kinds || {});
  const rows = [
    ["파서", meta.parser || "-"],
    ["Gold 통과", String(a.parsing_pass) + " / " + String(a.parsing_cases) + " (" + pct(a) + ")"],
    ["부분 통과", a.parsing_partial],
    ["모델 혼입", a.parsing_mix],
    ["출처", meta.source],
    ["Gold 검수", meta.gold_review],
    ["원본 PDF 총 페이지", meta.pdf_pages || "N/A"],
    ["쪽당 처리시간", Array.isArray(meta.ms_per_page) ? meta.ms_per_page.join(" / ") + "ms (잉크젯 / 레이저)" : "N/A"],
    ["BM25 Hit@5 (22문항)", a["hit@5"] != null ? fmtRatio(a["hit@5"]) : "미측정"],
    ["BM25 MRR@5 (22문항)", a["mrr@5"] != null ? fmtRatio(a["mrr@5"]) : "미측정"],
  ];
  return <section className="form-stack" id="exp-summary-grid">
    <p className="notice">로컬 파싱 실험에서 가져온 실제 측정 기록입니다. 이 실험은 웹 Lab의 질문 실행·Trace를 수행한 기록이 아닙니다. Gold는 사람 독립 검수 전이며 공식 Portal 점수가 아닙니다.</p>
    <dl className="facts">{rows.map(([label, value]) =>
      <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {b && <p className="notice">비교 실험: {comparison.name} — Gold {b.parsing_pass}/{b.parsing_cases} ({pct(b)}), 모델 혼입 {b.parsing_mix}건</p>}
    {comparison && !b && <p className="notice">선택한 비교 대상은 파싱 벤치마크가 아닙니다.</p>}
    <div className="block-head"><h3>Gold 유형별 결과</h3></div>
    <div className="table-wrap"><table className="data-table">
      <thead><tr><th>평가 유형</th><th>PASS / 전체</th><th>부분</th><th>모델 혼입</th></tr></thead>
      <tbody>{kinds.map(([name, v]) => <tr key={name}>
        <td>{name}</td><td>{v.pass} / {v.cases}</td><td>{v.partial}</td><td>{v.mix}</td>
      </tr>)}</tbody>
    </table></div>
  </section>;
}

export function ExperimentSummary({ experiment, comparison, list, indexes }) {
  if (experiment.notes?.imported_benchmark) return <ParsingBenchmarkSummary experiment={experiment} comparison={comparison} />;
  const parent = list.find((item) => item.experiment_id === experiment.parent_experiment_id);
  const changed = changedFieldLines(experiment.changed_fields);
  const settings = experiment.notes?.comparison?.settings;
  const a = experiment.summary || {};
  const b = comparison ? comparison.summary || {} : null;
  const index = (id) => indexLabel(indexes.find((item) => item.index_version === id), indexes);
  const facts = [
    ["상태", statusLabel(experiment.status)], ["데이터셋", experiment.dataset_name], ["담당자", experiment.owner],
    ["문항", a.n_questions], ["오류", a.n_errors || null],
    settings && ["저장한 설정", Object.entries(settings).map(([key, name]) => `${STAGE_SETTING_LABELS[key]} ${name}`).join(" · ")],
    indexes.length > 1 && ["인덱스", index(experiment.index_version)],
    parent && ["기준 실험", `${parent.name} · ${fmtTime(parent.created_at)}`],
    changed.length > 0 && ["바뀐 설정", changed.join("\n")],
    // 목적·가설은 아래 '결과 기록'의 실험 전 사고 기록에 한 번만 보여 준다
  ].filter((entry) => entry && entry[1] != null && entry[1] !== "");
  return <div id="exp-summary-grid" className="form-stack">
    <dl className="facts">{facts.map(([label, value]) =>
      <div key={label} className={label === "바뀐 설정" ? "fact-wide" : undefined}><dt>{label}</dt><dd>{value}</dd></div>)}
      {comparison && comparison.index_version !== experiment.index_version && <div className="notice fact-wide">
        두 실험의 인덱스가 다릅니다. {index(experiment.index_version)} / {index(comparison.index_version)}</div>}
      {comparison && comparison.dataset_name !== experiment.dataset_name && <div className="notice fact-wide">
        두 실험의 데이터셋이 다릅니다. {experiment.dataset_name} / {comparison.dataset_name}</div>}
    </dl>
    <div className="two-col">
      <div className="form-stack"><div className="block-head"><h3>검색·답변 지표</h3>
        {comparison && <div className="legend"><span><i />{experiment.name}</span><span><i className="b" />{comparison.name}</span></div>}</div>
        <MetricBars metrics={QUALITY} a={a} b={b} /></div>
      <div className="form-stack"><div className="block-head"><h3>지연 시간</h3></div><MetricBars metrics={LATENCY} a={a} b={b} time /></div>
    </div>
    <CacheSummary a={a} b={b} />
  </div>;
}

const FILTERS = {
  "": "전체", miss: "정답 못 찾음 (10위 밖)", citation: "인용 문제", unjudged: "미판정", wrong: "오답", right: "정답",
};
const SORT = [
  ["idx", "#", (row) => row.idx, true], ["question", "질문"], ["rank", "정답 순위", (row) => row.first_gold_rank ?? 99, true],
  ["validation", "인용", (row) => row.validation_status === "valid" ? 0 : row.validation_status ? 1 : 2],
  ["latency", "지연", (row) => Number(row.latency_ms) || 0, true],
  ["judge", "판정", (row) => row.answer_correct === true ? 0 : row.answer_correct === false ? 1 : 2],
];
const JUDGEMENTS = [[true, "정답", "active-ok"], [false, "오답", "active-bad"], [null, "미판정", "active-none"]];

function matches(row, filter) {
  switch (filter) {
    case "miss": return row.first_gold_rank == null || row.first_gold_rank > 10;
    case "citation": return row.validation_status && row.validation_status !== "valid";
    case "unjudged": return row.answer_correct == null;
    case "wrong": return row.answer_correct === false;
    case "right": return row.answer_correct === true;
    default: return true;
  }
}

function Judgment({ id, row, changed }) {
  const [save, { busy, error, result }] = useAction(async (correct) => {
    await api(`/experiments/${encodeURIComponent(id)}/judgements`, { method: "POST", body: { run_id: row.run_id, correct } });
    changed();
    return { correct };
  });
  const current = result ? result.correct : row.answer_correct ?? null;
  return <>
    <div className="judge-group" role="group" aria-label="답변 판정">{JUDGEMENTS.map(([value, label, css]) =>
      <Button key={label} disabled={busy || !row.run_id} className={`judge-btn${current === value ? ` ${css}` : ""}`}
        aria-pressed={current === value} onClick={() => save(value)}>{label}</Button>)}</div>
    {error && <Status error={error} />}
  </>;
}

/** 결과 기록을 쓰는 중이면 각 문항의 실행을 바로 근거로 붙이는 버튼 */
function EvidenceCell({ row, evidence }) {
  if (!row.run_id) return <td className="faint">-</td>;
  const added = evidence.runs.has(row.run_id);
  // 편집 패널 옆의 좁은 표에 맞게 짧게 보이되, 읽는 이름은 무엇을 하는지 드러나게 한다
  return <td><Button className="btn btn-quiet btn-sm evidence-btn" disabled={added}
    aria-label={added ? "근거에 추가됨" : "근거로 추가"}
    data-tip={added ? "이미 결과 기록의 근거에 있습니다" : "이 문항의 실행을 결과 기록 근거로 붙입니다"}
    onClick={() => evidence.add(row.run_id)}>{added ? "추가됨" : "+ 추가"}</Button></td>;
}

export function ResultsTable({ rows, id, changed, evidence = null, title = "문항별 결과" }) {
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState({ key: "idx", order: 1 });
  const [limit, setLimit] = useState(100);
  if (!rows.length) return null;
  const value = SORT.find(([key]) => key === sort.key)[2];
  const visible = rows.map((row, i) => ({ ...row, idx: i + 1 })).filter((row) => matches(row, filter))
    .sort((a, b) => (value(a) - value(b)) * sort.order || a.idx - b.idx);
  const max = Math.max(1, ...rows.map((row) => Number(row.latency_ms) || 0));
  return <section id="exp-results-wrap">
    <div className="block-head"><h3 className="sub-label">{title}</h3>
      <div className="result-tools"><label className="inline-label small">보기<select id="exp-result-filter" value={filter}
        onChange={(e) => { setFilter(e.target.value); setLimit(100); }}>
        {Object.entries(FILTERS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label><span className="small faint">{filter && `${rows.length}개 중 `}{visible.length}개</span></div>
    </div>
    <div className="table-wrap results-scroll" tabIndex={0} aria-label="문항별 결과 표"><table className="data-table results-table">
      <thead><tr>{evidence && <th>근거</th>}{SORT.map(([key, label, accessor, number]) => <th key={key} className={number ? "num" : undefined}
        aria-sort={sort.key === key ? sort.order > 0 ? "ascending" : "descending" : undefined}>
        {accessor ? <button type="button" className="sort-btn" data-sort={key}
          onClick={() => setSort({ key, order: sort.key === key ? -sort.order : 1 })}>{label}</button> : label}</th>)}</tr></thead>
      <tbody id="exp-results-tbody">{visible.slice(0, limit).map((row) => <tr key={row.run_id || row.idx}>
        {evidence && <EvidenceCell row={row} evidence={evidence} />}
        <td className="num faint" data-tip={row.question_id}>{row.idx}</td>
        <td className="question-cell">{row.trace_id ? <a href={href("traces", { trace: row.trace_id, source: "all" })}
          {...(evidence ? { target: "_blank", rel: "noopener", "data-tip": "기록을 쓰는 중이라 새 탭에서 엽니다" } : {})}>{row.question}</a> : row.question}</td>
        <td><RankStrip rank={row.first_gold_rank} /></td>
        <td>{row.validation_status ? <StatusTag status={row.validation_status} /> : "-"}</td>
        <td><span className="lat-cell" data-tip={fmtMs(row.latency_ms)}><Track pct={(row.latency_ms || 0) / max * 100} />
          <span className="mono small">{fmtShort(row.latency_ms)}</span></span></td>
        <td><Judgment id={id} row={row} changed={changed} /></td>
      </tr>)}
      {!visible.length && <tr><td colSpan={evidence ? 7 : 6} className="empty">조건에 맞는 문항이 없습니다.</td></tr>}</tbody>
    </table></div>
    {visible.length > limit && <Button className="btn btn-quiet btn-sm more-btn" onClick={() => setLimit(limit + 100)}>더 보기 ({visible.length - limit}개 남음)</Button>}
  </section>;
}

export function PairedAnswers({ pair, changed }) {
  const [open, setOpen] = useState(null);
  const first = pair[0].experiment;
  const active = pair.some(({ experiment }) => ["created", "queued", "running"].includes(experiment.status));
  const resume = first.notes.comparison.browser_key && !pair.some(({ experiment }) => experiment.status === "running")
    && pair.some(({ experiment }) => experiment.status === "created");
  const [continueRun, state] = useAction(async () => {
    await api(`/experiments/${encodeURIComponent(first.experiment_id)}/continue-comparison`, { method: "POST", sendKey: true });
    changed();
  });
  return <section id="exp-paired-answers" className="block">
    <div className="block-head"><h3>질문별 답변 비교</h3>
      {resume && <Button id="exp-continue-comparison" className="btn btn-sm" busy={state.busy} onClick={continueRun}>이어서 실행</Button>}</div>
    <p className="small faint">{pair.map(({ experiment }, i) => `${i ? "B" : "A"} ${statusLabel(experiment.status)} (${experiment.notes.comparison.provider === "mock" ? "Mock 테스트 답변" : experiment.notes.comparison.provider})`).join(" · ")}</p>
    {state.error && <Status error={state.error} />}
    <ol id="exp-paired-questions" className="rows">{(first.notes.questions || []).map((question, i) => {
      const results = pair.map(({ results }) => results.find((row) => row.question_id === `q${i + 1}`));
      const ready = results.every(Boolean) || !active;
      return <Row key={i} rank={i + 1} title={question} aside={<Button className="btn btn-sm" disabled={!ready}
        aria-haspopup="dialog" onClick={() => setOpen({ question, results })}>{ready ? "답변 나란히 보기" : "실행 대기"}</Button>} />;
    })}</ol>
    {open && <Modal id="paired-answer-preview" open onClose={() => setOpen(null)} title="답변 비교">
      <p>{open.question}</p><div className="two-col">{pair.map(({ experiment }, i) => {
        const result = open.results[i];
        const settings = experiment.notes.comparison.settings || {};
        return <section key={experiment.experiment_id} className="block">
          <h3>{i ? "B" : "A"} · {settings.chunking}</h3>
          <p className="small faint">{[settings.parse, settings.embed, settings.retrieval, settings.answer].filter(Boolean).join(" · ")}</p>
          <p className="comparison-answer">{result?.answer || result?.error || experiment.error || "답변 기록이 없습니다."}</p>
          <h4 className="sub-label">검색 순위와 출처</h4>
          <ol className="rows">{(result?.retrieved || []).map((source, j) => <li key={j} className="actions">
            <span className="small">{source.rank}위 · {source.source_file}</span>
            {source.pdf_pages?.[0] && <PdfLink file={source.source_file} page={source.pdf_pages[0]} />}</li>)}</ol>
          {result?.run_id && <ArtifactLink path={`runs/${result.run_id}.json`} label="실행 산출물 보기" />}
        </section>;
      })}</div>
    </Modal>}
  </section>;
}
