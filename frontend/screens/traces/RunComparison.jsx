import { useSearchQuery } from '../../lib/search.js';
import { PdfSourceLinks } from "../../components/previews.jsx";
import { Field, Select, TextInput } from "../../components/form.jsx";
import { Fragment, useEffect, useRef, useState } from "react";
import { HBar, Waterfall, timingsToStages } from "../../components/charts.jsx";
import { Button, Status } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { cacheSummaryText, fmtMs, fmtShort, fmtTime } from "../../lib/format.js";
import { sourcePageLabel } from "../../lib/source-pages.js";
import { useAsync } from "../../lib/hooks.js";
import { indexLabel, llmLabel, PART_LABELS, postLabel, retrievalLabel, statusLabel } from "../../lib/labels.js";
import { setRouteParams } from "../../lib/router.js";

const PAGE_SIZE = 20;
const RUN_SOURCES = { manual: "직접 실행한 질의", experiment: "실험 실행", all: "전체" };

function RunPicker({ slot, source, run, choose, active }) {
  const [draft, setDraft] = useState(null);
  const searchInput=useSearchQuery({active,syncURL:false});
  const [search, setSearch] = useState({ query: "", offset: 0 });
  const [results, setResults] = useState({ items: [], total: 0 });
  const [cursor, setCursor] = useState(0);
  const list = useRef(null);
  const key = slot.toLowerCase();
  const listId = `cmp-${key}-list`;
  const open = active && draft !== null;
  const candidates = useAsync((signal) => api("/runs", { query: { source, search: search.query, limit: PAGE_SIZE, offset: search.offset },
    signal, withTotal: true }), [source, search], { enabled: open, keep: false });
  const { items, total } = results;
  const more = items.length < total;
  const count = items.length + Number(more);
  const label = run?.question ? `${fmtTime(run.created_at)} · ${run.question}` : run?.run_id ? `주소로 연 실행 (${run.run_id})` : "";
  const close = () => setDraft(null);
  function openPicker() {
    setDraft("");
    searchInput.clear();
    setSearch({ query: "", offset: 0 });
    setResults({ items: [], total: 0 });
    setCursor(0);
  }
  function pick(index) {
    if (index === items.length && more && !candidates.loading) setSearch({ ...search, offset: items.length });
    else if (items[index]) { choose(items[index]); close(); }
  }

  useEffect(() => {
    if (!open) return;
    const query = searchInput.query;
    if (query === search.query) return;
    setSearch({query,offset:0});setResults({items:[],total:0});setCursor(0);
  },[open,searchInput.query,search.query]);

  useEffect(() => {
    const page = candidates.data;
    if (!open || !page) return;
    setResults((prior) => ({ items: search.offset ? [...prior.items.slice(0, search.offset), ...page.data] : page.data, total: page.total }));
  }, [open, candidates.data, search.offset]);

  useEffect(() => {
    if (!open || !count) return;
    const row = list.current?.children[cursor];
    if (!row) return;
    const node = list.current;
    if (row.offsetTop < node.scrollTop) node.scrollTop = row.offsetTop;
    else if (row.offsetTop + row.offsetHeight > node.scrollTop + node.clientHeight) node.scrollTop = row.offsetTop + row.offsetHeight - node.clientHeight;
  }, [open, cursor, count]);

  return <div className="combo" id={`cmp-combo-${key}`}>
    <label htmlFor={`cmp-${key}-input`} className="combo-label"><span className={`slot${key === "b" ? " b" : ""}`}>{slot}</span>실행</label>
    <div className="combo-box">
      <TextInput ellipsis id={`cmp-${key}-input`} role="combobox" aria-autocomplete="list" aria-controls={listId} aria-expanded={open}
        aria-activedescendant={open && cursor < count ? `${listId}-${cursor}` : undefined} autoComplete="off" spellCheck={false}
        placeholder="질문으로 찾기" value={draft ?? label} onFocus={openPicker} onClick={() => { if (!open) openPicker(); }} onBlur={close}
        onCompositionStart={searchInput.inputProps.onCompositionStart} onCompositionEnd={event=>{setDraft(event.currentTarget.value);searchInput.inputProps.onCompositionEnd(event);}}
        onChange={(event) => {setDraft(event.target.value);searchInput.setValue(event.target.value);}} onKeyDown={(e) => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === "Escape" && open) { e.preventDefault(); close(); }
          if (e.key === "Enter" && open) { e.preventDefault(); pick(cursor); }
          if (["ArrowDown", "ArrowUp"].includes(e.key)) {
            e.preventDefault();
            if (!open) openPicker();
            else setCursor(Math.min(Math.max(0, count - 1), Math.max(0, cursor + (e.key === "ArrowDown" ? 1 : -1))));
          }
        }} />
      <ul ref={list} id={listId} className="combo-list" role="listbox" aria-label={`실행 ${slot} 후보`} hidden={!open}>
        {items.map((item, index) => <li id={`${listId}-${index}`} key={item.run_id} role="option" className="combo-opt"
          aria-selected={index === cursor} onMouseDown={(e) => e.preventDefault()} onClick={() => pick(index)}>
          <span className="combo-q">{item.question || "질문 없음"}</span>
          <span className="combo-meta">{[fmtTime(item.created_at), item.status !== "ok" && statusLabel(item.status), fmtShort(item.total_ms),
            item.experiment_id && "실험 실행"].filter(Boolean).join(" · ")}</span>
        </li>)}
        {!items.length && <li className="combo-empty" role="presentation">{candidates.error?.message ||
          (candidates.loading ? "불러오는 중…" : "조건에 맞는 실행이 없어요.")}</li>}
        {more && <li id={`${listId}-${items.length}`} className="combo-more" role="option" aria-selected={items.length === cursor}
          onMouseDown={(e) => e.preventDefault()} onClick={() => pick(items.length)}>더 보기 ({total - items.length}건 남음)</li>}
      </ul>
    </div>
    <input type="hidden" id={`cmp-run-${key}`} value={run?.run_id || ""} />
  </div>;
}

function comparisonFields({ run, result }, indexes) {
  return [
    ["질문", run.question], ["상태", statusLabel(run.status)], ["총 시간", `${((run.total_ms||0)/1000).toFixed(3)}초`],
    ["인덱스", indexLabel(indexes.find((item) => item.index_version === run.index_version), indexes), run.index_version],
    [PART_LABELS.retrieval, retrievalLabel(result?.config), null, true],
    ["먼저 고를 조각 수", result?.config?.retrieval?.at(-1)?.top_k, null, true],
    [PART_LABELS.post, postLabel(result?.config), null, true],
    ["LLM", result?.generation && llmLabel(result.generation), null, true],
    ["토큰", result?.generation && `${result.generation.input_tokens ?? 0} → ${result.generation.output_tokens ?? 0}`],
    ["근거 확인", result?.validation?.status && statusLabel(result.validation.status)],
    ["캐시", cacheSummaryText(result?.cache) || "기록 없음"],
  ];
}

function ComparisonTable({ pair, indexes }) {
  const [a, b] = pair.map((data) => comparisonFields(data, indexes));
  const rows = a.map(([label, value, tip, config], i) => ({
    label, values: [value, b[i][1]], tips: [tip, b[i][2]], config, different: String(tip || value || "-") !== String(b[i][2] || b[i][1] || "-"),
  })).filter((item) => item.label !== "인덱스" || item.different || indexes.length > 1);
  const hashes = pair.map(({ run }) => run.pipeline_config_hash);
  if (hashes[0] !== hashes[1] && !rows.some((row) => row.config && row.different)) {
    rows.push({ label: "그 밖의 설정", values: ["다름", "다름"], tips: hashes, different: true });
  }
  return <div className="table-wrap"><table id="cmp-table" className="data-table compare-table">
    <colgroup><col className="c-label" /><col /><col /></colgroup>
    <thead><tr><th><span className="sr-only">항목</span></th>{pair.map(({ run }, i) => <th key={i} data-tip={run.run_id}>
      <span className={`slot${i ? " b" : ""}`}>{i ? "B" : "A"}</span>{fmtTime(run.created_at)}</th>)}</tr></thead>
    <tbody>{rows.map((row) => <tr key={row.label}><th scope="row">{row.label}</th>{row.values.map((value, i) =>
      <td key={i} className={row.different ? "diff" : undefined} data-tip={row.tips[i]}>{value ?? "-"}</td>)}</tr>)}</tbody>
  </table></div>;
}

function ComparisonSections({ pair }) {
  const hits = pair.map((item) => (item.result?.retrieval || []).slice(0, 5));
  const timing = pair.map((item) => timingsToStages(item.result?.stage_timings_ms, item.result?.cache));
  const timeMax = Math.max(0, ...timing.flatMap((stages) => stages.map((stage) => (stage.start || 0) + stage.ms)));
  const scoreMax = Math.max(0, ...hits.flat().map((hit) => Number(hit.score) || 0));
  const sections = [
    ["답변", ({ run, result }) => {
      const answer = run.error || result?.final_answer || result?.generation?.answer;
      return <pre className={`answer-box${answer ? "" : " is-empty"}`}>{answer ||
        (run.status === "running" ? "실행 중이라 아직 결과가 없어요." : result?.retrieval?.length ? "검색만 실행했어요." : "답변 없음")}</pre>;
    }],
    ["검색 상위 5건", (_, i) => hits[i].length ? <div className="hbars">{hits[i].map((hit, n) =>
      <HBar key={n} label={`#${hit.rank} ${sourcePageLabel(hit)} ${hit.section_title || ""}`} value={Number(hit.score)} max={scoreMax}
        text={Number(hit.score).toFixed(3)} tip={`${hit.source_file} · ${sourcePageLabel(hit)}`} className={i ? "b" : ""} wide />
    )}</div> : <p className="cmp-empty">검색 결과 없음</p>],
    ["단계별 시간", (_, i) => <Waterfall stages={timing[i]} scaleTotal={timeMax} fillClass={i ? "b" : ""} seconds />],
  ];
  return <div id="cmp-sections" className="cmp-rows">{sections.map(([label, render]) => <Fragment key={label}>
    <div className="cmp-label">{label}</div>
    {pair.map((item, i) => <div key={i} className={`cmp-cell${i ? " b" : ""}`}>
      <h3 className="cmp-side-label">실행 {i ? "B" : "A"}</h3>{render(item, i)}</div>)}
  </Fragment>)}</div>;
}

export function RunComparison({ active, routeA, routeB, refresh, indexes }) {
  const [source, setSource] = useState("manual");
  const [picks, setPicks] = useState(null);
  const [selection, setSelection] = useState(null);
  const latest = useAsync((signal) => api("/runs", { query: { source, limit: 50 }, signal }), [source, refresh],
    { enabled: active, keep: false });
  const ids = routeA && routeB ? [routeA, routeB] : null;
  const current = selection || ids;
  const details = useAsync((signal) => Promise.all(current.map((id) => api(`/runs/${encodeURIComponent(id)}`, { signal }))),
    [current?.[0], current?.[1], refresh], { enabled: Boolean(active && current), keep: false });
  const pair = details.data;
  const choices = picks || (ids ? ids.map((id) => pair?.find(({ run }) => run.run_id === id)?.run || { run_id: id }) : recommendedPair(latest.data || []));
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!active || !routeA || !routeB) return;
    setSelection([routeA, routeB]);
    setPicks(null);
  }, [active, routeA, routeB]);
  const choose = (index, item) => setPicks(index === 0 ? [item, choices[1]] : [choices[0], item]);
  function compare() {
    const a = choices[0]?.run_id;
    const b = choices[1]?.run_id;
    if (!a || !b) { setError(new Error("비교할 두 실행을 선택하세요.")); return; }
    setError(null);
    setSelection([a, b]);
    setRouteParams({ a, b });
    details.reload();
  }
  return <>
    <div className="inline-form toolbar keep cmp-pickers">
      <Field label="종류"><Select id="cmp-source" value={source} onChange={(e) => {
        setSource(e.target.value); setPicks(null); setSelection(null); setRouteParams({ a: null, b: null });
      }}>{Object.entries(RUN_SOURCES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</Select></Field>
      <RunPicker key={`a-${source}`} slot="A" source={source} run={choices[0]} choose={(item) => choose(0, item)} active={active} />
      <Button id="cmp-swap-btn" className="btn btn-quiet" aria-label="A와 B 바꾸기" onClick={() => setPicks([choices[1], choices[0]])}>⇄</Button>
      <RunPicker key={`b-${source}`} slot="B" source={source} run={choices[1]} choose={(item) => choose(1, item)} active={active} />
      <Button id="cmp-run-btn" className="btn btn-primary" busy={details.loading} onClick={compare}>비교</Button>
    </div>
    <Status id="cmp-status" error={error || details.error || latest.error} loading={details.loading}>{details.loading && "불러오는 중…"}</Status>
    {pair && <LearningPair pair={pair} />}
    {pair && <div id="cmp-grid" className="cmp-wrap"><ComparisonTable pair={pair} indexes={indexes} /><ComparisonSections pair={pair} /></div>}
  </>;
}


function recommendedPair(rows) {
  for (const row of rows) {const other=rows.find(item=>item.run_id!==row.run_id && item.question===row.question);if(other)return [row,other];}
  return rows.slice(0,2);
}
function LearningPair({pair}) {
  const summaries=useAsync(signal=>Promise.all(pair.map(item=>api(`/learning/traces/${encodeURIComponent(item.run.trace_id)}`,{signal}))),[pair[0].run.run_id,pair[1].run.run_id]);
  return <div className="learning-comparison"><p>같은 질문의 다른 실행을 먼저 추천해요. 정답 판정은 답의 내용 전체가 아닌 정답 쪽을 근거로 썼는지예요.</p>
    <Status error={summaries.error}/><div className="example-pair">{summaries.data?.map((item,i)=><section key={i} className="block"><h3>{i?'B':'A'} · 질문과 답</h3><p>{item.question}</p><pre className="answer-box">{item.answer}</pre><div className="trace-citation-chips">{item.citations.map((row,j)=><PdfSourceLinks key={j} source={row} citation/>)}</div><strong>{item.verdict}</strong><p>{item.validation_text} · {item.seconds.toFixed(2)}초</p><p>{item.settings.join(' · ')}</p></section>)}</div>
  </div>;
}
