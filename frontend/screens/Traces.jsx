import { useSearchQuery } from '../lib/search.js';
import { SearchInput } from '../components/SearchInput.jsx';
import { TraceSummary, TraceChunkCards } from "./traces/TraceSummary.jsx";
import { Term } from "../components/Glossary.jsx";
import { plain } from "../lib/glossary.js";
import { FilterChip, Select, TextInput } from "../components/form.jsx";
import { useEffect, useReducer, useRef, useState } from "react";
import { Button, Loading, ScreenTitle, SelectableList, Status } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { creatorLabel, fmtMs, fmtShort, fmtTime } from "../lib/format.js";
import { useAsync, useCompactLayout } from "../lib/hooks.js";
import { indexLabel } from "../lib/labels.js";
import { indexes, useOperatorLabels } from "../lib/resources.js";
import { href, navigate, setRouteParams, useScreenParams } from "../lib/router.js";
import { RunComparison } from "./traces/RunComparison.jsx";
import { StageDetail } from "./traces/StageDetail.jsx";
import { TraceGraph } from "./traces/TraceGraph.jsx";

const PAGE_SIZE = 50;
const SOURCES = { all: "전체", manual: "직접 실행한 질의", submission: "공식 제출", work: "개인 작업 단계", experiment: "실험 실행" };
const TABS = [["stages", "질문 실행"], ["compare", "두 실행 비교"]];

function traceTitle(trace, available) {
  if (trace?.question) return trace.question;
  const index = available.find((item) => item.trace_id === trace?.trace_id);
  if (index) return `검색 색인 만들기 (${indexLabel(index, available)})`;
  if (trace?.stage_type === "offline") return "검색 색인 만들기";
  return trace?.started_at ? `질문에 답하기 (${fmtTime(trace.started_at)})` : "질문에 답하기";
}

function TraceDetail({ id, trace, available, refresh, active, reveal }) {
  const compact = useCompactLayout();
  const [chosen, setSelected] = useState(null);
  const [focusStage, setFocusStage] = useState(0);
  const title = useRef(null);
  const stageTitle = useRef(null);
  const { anySlot } = useOperatorLabels();
  const detail = useAsync((signal) => api(`/learning/traces/${encodeURIComponent(id)}`, { signal }), [id, refresh], { enabled: active });
  const stages = detail.data?.stations || [];
  const learning=detail.data;
  const selected=chosen ?? -1;
  const start = Math.min(...stages.map((stage) => Date.parse(stage.start_time)).filter(Number.isFinite));
  const end = Math.max(...stages.map((stage) => Date.parse(stage.end_time)).filter(Number.isFinite));
  const cache = stages.filter((stage) => stage.cache_hit != null);
  const cached = cache.filter((stage) => stage.cache_hit === 1);
  const saved = cached.reduce((total, stage) => total + (stage.cache_saved_ms || 0), 0);
  const stage = stages[selected] || stages[0];

  useEffect(() => {
    if (!active || !compact || !reveal || !stages.length) return;
    title.current?.focus({ preventScroll: true });
    title.current?.scrollIntoView({ block: "start" });
  }, [active, compact, reveal, stages.length]);

  useEffect(() => {
    if (!focusStage || !compact) return;
    stageTitle.current?.focus({ preventScroll: true });
    stageTitle.current?.scrollIntoView({ block: "nearest" });
  }, [focusStage, compact]);

  function choose(index) { setSelected(index); setFocusStage((n) => n + 1); }

  return <Loading as="section" className="detail-pane" busy={detail.loading && !stage}>
    <Status id="trace-detail-status" error={detail.error} loading={detail.loading}>
      {detail.loading && !stage ? "불러오는 중…" : detail.data && !stage ? "이 실행 기록의 단계를 찾을 수 없어요." : ""}
    </Status>
    {stage && <div id="trace-detail">
      <div className="detail-head">
        <h2 id="trace-detail-title" ref={title} tabIndex={-1}>질문 실행 결과</h2>
        <p className="small faint">작업자 {creatorLabel(trace || {})}  {stages.length}단계  전체 {((Number.isFinite(end - start) ? end - start : stage.duration_ms)/1000).toFixed(2)}초  {fmtTime(stages[0].start_time)}
          {cache.length > 0 && `  캐시 적중 ${cached.length}/${cache.length}단계`}{saved > 0 && ` (약 ${fmtShort(saved)} 절약)`}</p>
      </div>
      <div className="trace-summary-slot">{learning && <TraceSummary data={learning} traceId={id} runId={trace?.run_id}/>}</div>
      <section className="trace-section" aria-label="파이프라인 흐름">
        <div className="block-head"><h3 className="sub-label">흐름과 시간</h3><div className="legend small trace-legend">
          <span><i data-line="prep" />준비, 찾기</span><span><i data-line="answer" />질문, 답</span>
        </div></div>
        <TraceGraph stages={stages} selected={selected} onSelect={choose} operatorLabel={anySlot} learning={learning} traceId={id} />
      </section>
      {selected >= 0 && learning?.stations[selected] && <TraceChunkCards station={learning.stations[selected]} question={learning.question}/>}
      {selected >= 0 && <section className="trace-stage-extra" aria-label="고른 역의 입력과 출력"><StageDetail key={stage.stage_id} stage={stage} stages={stages} index={trace?.index_version} heading={stageTitle} operatorLabel={anySlot} /></section>}
    </div>}
  </Loading>;
}

/** 받은 실행 기록 목록: 첫 쪽이거나 필터가 바뀌면 새로 시작하고, 다음 쪽은 이어 붙인다 (같은 Trace 는 새 값으로). */
function tracePages(state, { filters, page, items }) {
  if (page === 0 || state.filters !== filters) return { filters, items };
  const merged = new Map(state.items.map((item) => [item.trace_id, item]));
  for (const item of items) merged.set(item.trace_id, item);
  return { filters, items: [...merged.values()] };
}

function StageTab({ active, params, refresh, available, category }) {
  // 필터는 주소 값 (q, source, err) 에서 읽는다. 입력 칸은 찾기를 누르기 전까지의 초안만 따로 둔다.
  const search = params.get("q") || "";
  const source = Object.hasOwn(SOURCES, params.get("source")) ? params.get("source") : "all";
  const errors = params.get("err") === "1";
  const wrong=params.get("wrong")==="1",invalid=params.get("invalid")==="1";
  const filters = JSON.stringify([search, source, errors,category,wrong,invalid]);
  const searchInput=useSearchQuery({active});
  const query=searchInput.value;
  const [paging, setPaging] = useState({ filters, refresh, page: 0 });
  const page = paging.filters === filters && paging.refresh === refresh ? paging.page : 0;
  const [list, receive] = useReducer(tracePages, { filters, items: [] });
  const paged = list.items;
  const requested = params.get("trace");
  const selectedTrace = useAsync((signal) => api("/traces", { signal, query: { trace_id: requested, limit: 1 } }),
    [requested, refresh], { enabled: Boolean(active && requested && !paged.some((item) => item.trace_id === requested)), keep: false });
  const extra = selectedTrace.data?.[0];
  useEffect(()=>{if(active && requested && extra?.stage_type==="offline" && category==="questions")navigate(href("jobs",{trace:requested}),{replace:true});},[active,requested,extra?.stage_type,category]);
  const traces = extra && !paged.some((item) => item.trace_id === extra.trace_id) ? [extra, ...paged] : paged;
  const listPane = useRef(null);
  const [reveal, setReveal] = useState(false);
  const current = params.get("trace") || traces[0]?.trace_id;
  const response = useAsync(async (signal) => {
    const result = await api("/learning/trace-list", { signal,
      query: { search, source, errors_only:errors, category, wrong, invalid, limit:PAGE_SIZE,offset:page*PAGE_SIZE } });
    if (!signal.aborted) receive({filters,page,items:result.records});
    return {data:result.records,total:result.total};
  }, [filters, page, refresh], { enabled: active });
  const more = useRef(null);
  const hasMore = paged.length < (response.data?.total || 0);
  useEffect(() => {
    const node = more.current;
    if (!active || !node || !hasMore || response.loading || response.error) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        setPaging(previous => previous.filters === filters && previous.refresh === refresh && previous.page > page
          ? previous : { filters, refresh, page: page + 1 });
      }
    }, { root: node.closest('ul'), rootMargin: '0px 0px 240px 0px' });
    observer.observe(node);
    return () => observer.disconnect();
  }, [active, hasMore, response.loading, response.error, paged.length, filters, page, refresh]);

  useEffect(() => {
    if (!active) return;
    const selected = listPane.current?.querySelector('[aria-current="true"]');
    const list = selected?.closest("ul");
    if (!list) return;
    const item = selected.getBoundingClientRect(), bounds = list.getBoundingClientRect();
    if (item.bottom > bounds.bottom) list.scrollTop += item.bottom - bounds.bottom;
    else if (item.top < bounds.top) list.scrollTop -= bounds.top - item.top;
  }, [active, current]);

  function filter(nextSearch, nextSource, nextErrors) {
    searchInput.setValue(nextSearch.trim());
    setPaging({ filters: null, page: 0 });
    setReveal(false);
    setRouteParams({ q: nextSearch.trim(), source: nextSource === "all" ? null : nextSource, err: nextErrors ? "1" : null, trace: null });
    response.reload();
  }
  return <>
    <section ref={listPane} className="list-pane" aria-label="실행 기록 목록">
      <form id="trace-filter" className="filter keep trace-filter" role="search" onSubmit={(e) => { e.preventDefault(); filter(query, source, errors); }}>
        <label htmlFor="trace-search" className="sr-only">질문으로 찾기</label>
        <SearchInput compact id="trace-search" search={searchInput} placeholder="질문 내용으로 찾기" />
        <div className="trace-filter-source"><label htmlFor="trace-source">실행 종류</label>
          <Select id="trace-source" value={source} onChange={(e) => filter(query, e.target.value, errors)}>
            {Object.entries(SOURCES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</Select></div>
        <fieldset className="trace-filter-chips"><legend className="sr-only">문제 있는 실행만 보기</legend>
          <FilterChip tone="miss" checked={wrong} onChange={event=>setRouteParams({wrong:event.target.checked ? "1" : null,trace:null})}>정답 놓침</FilterChip>
          <FilterChip tone="warn" checked={invalid} onChange={event=>setRouteParams({invalid:event.target.checked ? "1" : null,trace:null})}>쪽수 안 맞음</FilterChip>
          <FilterChip tone="stop" id="trace-errors" checked={errors} onChange={(e) => filter(query, source, e.target.checked)}>멈춤</FilterChip>
        </fieldset>
      </form>
      <Status id="trace-list-status" error={response.error} loading={response.loading}>
        {response.loading ? "목록을 불러오는 중이에요." : !traces.length && "조건에 맞는 실행 기록이 없어요."}
      </Status>
      <p className="small faint list-count">{`${category === "questions" ? "질문 실행" : "색인 만들기, 작업"} ${response.data ? `${response.data.total.toLocaleString("ko")}개 중 최근 ${paged.length.toLocaleString("ko")}개` : "목록을 불러오고 있어요."}`}
        {(search || source !== "all" || errors || wrong || invalid) && <>  <button type="button" className="link-btn trace-filter-reset" onClick={() => { searchInput.setValue(""); setRouteParams({ q: null, source: null, err: null, wrong: null, invalid: null, trace: null }); }}>조건 지우기</button></>}
        {traces.length > paged.length && "  선택한 실행 기록 1건 별도 표시"}</p>
      <SelectableList label="실행 기록 목록" current={current} onSelect={(id) => { setReveal(true); setRouteParams({ trace: id }); }}
        footer={hasMore ? <li ref={more} className="list-load-more" role="status">{response.error
          ? <Button onClick={response.reload}>목록 다시 불러오기</Button> : response.loading ? '다음 답변을 불러오는 중…' : '아래로 내리면 답변을 더 불러와요.'}</li> : null}
        items={traces.map((trace) => ({
          key: trace.trace_id, label: <span className="trace-list-q">{traceTitle(trace, available)}</span>, error: Boolean(trace.has_error) || trace.run_status === 'error',
          meta: <span className="trace-list-meta">
            {trace.answer_preview && <span className="answer-preview">{trace.answer_preview}</span>}
            <span>{creatorLabel(trace)}</span>
            {trace.gold_used != null && <span className="trace-list-badge" data-tone={trace.gold_used ? "good" : "miss"}>{trace.gold_used ? "정답 찾음" : "정답 놓침"}</span>}
            {(trace.has_error || trace.run_status === 'error') ? <span className="trace-list-badge" data-tone="stop">멈춤</span>
              : trace.validation && trace.validation !== 'valid' && <span className="trace-list-badge" data-tone="warn">쪽수 확인</span>}
            <span>{((trace.seconds ?? (trace.total_ms || 0)/1000)).toFixed(2)}초</span>
            {trace.started_at && <span>{fmtTime(trace.started_at)}</span>}
          </span>,
        }))} />
    </section>
    {current ? <TraceDetail key={current} id={current} trace={traces.find((item) => item.trace_id === current)}
      available={available} refresh={refresh} active={active} reveal={reveal || Boolean(params.get("trace"))} />
      : <section className="detail-pane"><Status>실행 기록을 고르면 지나온 단계와 시간을 볼 수 있어요.</Status></section>}
  </>;
}

export function Traces({ active }) {
  const params = useScreenParams(active);
  const { data: available = [] } = indexes.use();
  const [refresh, reload] = useState(0);
  const tab = ["compare","work"].includes(params.get("tab")) ? params.get("tab") : "stages";
  const switchTab = (name) => setRouteParams({ tab: name === "stages" ? null : name,
    trace:null,source:null,q:null,err:null,wrong:null,invalid:null });
  return <section id="view-traces" className="view-section">
    <header className="page-head"><div><ScreenTitle>답변</ScreenTitle><p>질문과 답변을 찾고, 근거와 실행 상세를 확인하세요.</p></div><div className="actions"><Button id="traces-refresh" className="btn btn-quiet" onClick={() => reload((n) => n + 1)}>새로고침</Button><a className="btn btn-primary" href={href("home")}>질문하기</a></div></header>
    <div className="trace-tabs-row"><div className="tabs" role="tablist" aria-label="실행 기록 보기" onKeyDown={(e) => {
      const buttons = [...e.currentTarget.children];
      const current = buttons.indexOf(e.target);
      if (current < 0 || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
      e.preventDefault();
      const next = e.key === "Home" ? 0 : e.key === "End" ? buttons.length - 1 : (current + 1) % buttons.length;
      switchTab(TABS[next][0]);
      buttons[next].focus();
    }}>
      {TABS.map(([name, label]) => <button type="button" key={name} id={`trace-${name}-tab`} className="tab-btn" data-trace-tab={name}
        role="tab" tabIndex={tab === name ? 0 : -1} aria-selected={tab === name} aria-controls={name === "compare" ? "trace-tab-compare" : "trace-tab-stages"}
        onClick={() => switchTab(name)}>{label}</button>)}
    </div></div>
    <div id="trace-tab-stages" className="split" role="tabpanel" aria-labelledby={tab === "work" ? "trace-work-tab" : "trace-stages-tab"} hidden={tab === "compare"}>
      <StageTab active={active && tab !== "compare"} params={params} refresh={refresh} available={available} category={tab === "work" ? "work" : "questions"} />
    </div>
    <div id="trace-tab-compare" role="tabpanel" aria-labelledby="trace-compare-tab" hidden={tab !== "compare"}>
      <RunComparison active={active && tab === "compare"} routeA={params.get("a")} routeB={params.get("b")} refresh={refresh} indexes={available} />
    </div>
  </section>;
}
