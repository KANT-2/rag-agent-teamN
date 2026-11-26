import { useSearchQuery } from '../lib/search.js';
import { SearchInput } from '../components/SearchInput.jsx';
import { ExperimentReflection,ExperimentTree } from '../components/ExperimentReflection.jsx';
import { ExperimentInsight } from '../components/ExperimentInsight.jsx';
import { ExperimentProgress } from '../components/ExperimentProgress.jsx';
import { metricStory } from "../lib/metric-story.js";
import { SettledContent } from '../components/SettledContent.jsx';
import { STARTERS } from "../lib/experiment-starters.js";
import { plain } from "../lib/glossary.js";
import { creatorLabel, displayName } from "../lib/format.js";
import { Select, TextInput } from "../components/form.jsx";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Empty, Loading, LoadState, Row, ScreenTitle, SelectableList, Status, StatusTag } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { fmtRatio, fmtTime } from "../lib/format.js";
import { useAsync, useCompactLayout } from "../lib/hooks.js";
import { jobProgress, useJobs } from "../lib/jobs.js";
import { JOB_KIND_LABELS } from "../lib/labels.js";
import { experimentNotes, experiments, indexes } from "../lib/resources.js";
import { setRouteParams, useRoute } from "../lib/router.js";
import { NewExperimentDialog } from "./experiments/ExperimentDialogs.jsx";
import { DECISIONS, ExperimentNote, NoteComparison, VERDICTS } from "./experiments/ExperimentNotes.jsx";
import { ExperimentSummary, PairedAnswers, ResultsTable } from "./experiments/ExperimentResults.jsx";
import { ExperimentSelect } from "./experiments/ExperimentSelect.jsx";
import { RenameButton } from "../components/RenameButton.jsx";
import { ComparisonOverview, comparisonRows } from "./experiments/ComparisonOverview.jsx";

const PAGE_SIZE = 50;
const NO_COMPARISON = "none";
const comparisonParam = (params) => params.get("cmp") === NO_COMPARISON ? "" : params.get("cmp");
const NOTE_IDLE = { editing: false, evidenceRuns: [] };

/** 목록 한 줄에 붙이는 사람 기록 요약 */
function noteTag(note) {
  if (!note) return null;
  const parts = [note.verdict && VERDICTS[note.verdict], note.decision && DECISIONS[note.decision]].filter(Boolean);
  return <span key="note" className="list-note">기록{parts.length ? ` ${parts.join(", ")}` : " 있음"}</span>;
}

const smoothScroll = () => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

/** 긴 상세 화면에서 구역으로 바로 옮겨 가는 줄. 키보드, 화면 읽기 사용자도 따라가게 초점도 옮긴다. */
function jumpTo(target) {
  const node = document.getElementById(target);
  if (!node) return;
  if (!node.hasAttribute("tabindex")) node.setAttribute("tabindex", "-1");
  node.focus({ preventScroll: true });
  node.scrollIntoView({ block: "start", behavior: smoothScroll() });
}

function SectionNav({ sections }) {
  return <nav className="detail-nav" aria-label="실험 상세 구역">{sections.filter(Boolean).map(([target, label]) =>
    <button key={target} type="button" className="detail-nav-btn" onClick={() => jumpTo(target)}>{label}</button>)}
  </nav>;
}

export function Experiments({ active }) {
  const { params } = useRoute();
  const experimentList = experiments.use();
  const all = experimentList.data || [];
  const legacy=useAsync(signal=>api("/experiments/work-comparisons",{signal}),[],{enabled:active});
  const notesRequest=experimentNotes.use();
  const noteList=notesRequest.data || [];
  const noteOf = new Map(noteList.map((note) => [note.experiment_id, note]));
  const [noteVersion, setNoteVersion] = useState(0);
  const indexesRequest=indexes.use();
  const availableIndexes=indexesRequest.data || [];
  const { finished } = useJobs();
  const [selection, select] = useState(params.get("exp"));
  const [other, setOther] = useState(comparisonParam(params));
  const search=useSearchQuery({active});
  const [dataset, setDataset] = useState("");
  const [tree,setTree]=useState(false);
  const [sort, setSort] = useState("recent");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [dialog, setDialog] = useState(params.get("new") && params.get('new')!=='repeat' ? { kind:"new", initial:params.get("new"),workBase:params.get("work") } : null);
  const [detailTab, setDetailTab] = useState('results');
  const repeated=useAsync(signal=>api(`/experiments/${encodeURIComponent(params.get('base'))}`,{signal}),[params.get('base')],{enabled:active && params.get('new')==='repeat' && Boolean(params.get('base'))});
  useEffect(()=>{if(repeated.data?.experiment && params.get('new')==='repeat'){setDialog({kind:'new',base:repeated.data.experiment,initial:'chunks'});setRouteParams({new:null,base:null});}},[repeated.data,params.get('new')]);
  const [reveal, setReveal] = useState(false);
  const compact = useCompactLayout();
  const heading = useRef(null);
  // 결과 기록 편집: 넓은 화면에서는 폼을 오른쪽 고정 패널(dock)로 빼 결과 표를 보면서 쓴다
  const [noteStatus, setNoteStatus] = useState(NOTE_IDLE);
  const [dock, setDock] = useState(null);
  const noteHandle = useRef(null);

  const query = search.query.toLocaleLowerCase();
  const filtered = all.filter((item) => (!dataset || item.dataset_name === dataset) &&
    [item.name, item.owner, item.dataset_name].some((text) => text?.toLocaleLowerCase().includes(query)));
  if (sort === "name") filtered.sort((a, b) => a.name.localeCompare(b.name, "ko"));
  if (sort === "hit5") filtered.sort((a, b) => (b.summary?.["hit@5"] ?? -1) - (a.summary?.["hit@5"] ?? -1));
  const visible = filtered.slice(0, limit);
  // 고른 실험이 없으면 비교 기록 표(개요)를 보여 준다
  const id = selection || null;
  const overview = !id;
  // 필터를 지우면 다시 보이는 경우만 알린다 (없는 실험 ID 로 들어온 경우는 필터와 상관없다)
  const hiddenSelection = Boolean(id && all.some((exp) => exp.experiment_id === id) && !filtered.some((exp) => exp.experiment_id === id));
  const detail = useAsync((signal) => api(`/experiments/${encodeURIComponent(id)}`, { signal }),
    [id, finished], { enabled: Boolean(active && id) });
  const data = detail.data?.experiment.experiment_id === id ? detail.data : null;
  const noteRequest=useAsync(signal=>api(`/experiments/${encodeURIComponent(id)}/note`,{signal}),
    [id,data?.experiment.status,data?.experiment.active_attempt,noteVersion],{enabled:Boolean(active && data && detailTab === 'notes')});
  const comparisonId = other === "" ? "" : other || data?.experiment.notes?.comparison?.peer;
  const compare = useAsync((signal) => api(`/experiments/${encodeURIComponent(comparisonId)}`, { signal }),
    [comparisonId, finished], { enabled: Boolean(active && comparisonId && comparisonId !== id) });
  const b = compare.data?.experiment.experiment_id === comparisonId && comparisonId !== id ? compare.data : null;
  const peer = data?.experiment.notes?.comparison;
  const pair = data && b && peer?.peer === b.experiment.experiment_id
    ? (peer.position === 0 ? [data, b] : [b, data]) : null;

  // A, its peer and their independently loaded notes must occupy their final
  // layout before the first paint. A later refresh keeps already visible content.
  const identity=JSON.stringify([id || '',comparisonId || '']);
  const [noteSettledFor,setNoteSettled]=useState(null),[comparisonSettledFor,setComparisonSettled]=useState(null);
  const noteSettled=useCallback(settled=>{if(settled)setNoteSettled(identity);},[identity]);
  const comparisonSettled=useCallback(settled=>{if(settled)setComparisonSettled(identity);},[identity]);
  const [learningSettled,setLearningSettled]=useState({});
  const insightSettled=useCallback(ok=>{if(ok)setLearningSettled(prior=>({...prior,insight:identity}));},[identity]);
  const progressSettled=useCallback(ok=>{if(ok)setLearningSettled(prior=>({...prior,progress:identity}));},[identity]);
  const reflectionSettled=useCallback(ok=>{if(ok)setLearningSettled(prior=>({...prior,reflection:identity}));},[identity]);
  const listReady=Boolean(experimentList.data || experimentList.error);
  const empty=Boolean(experimentList.data && !all.length);
  const metadataReady=Boolean(indexesRequest.data || indexesRequest.error);
  const ready = Boolean(data && (!comparisonId || comparisonId === id || b || compare.error));

  const expParam = params.get("exp");
  const cmpParam = comparisonParam(params);
  useEffect(() => {
    if (active && params.get('new') && params.get('new')!=='repeat') { setDialog({kind:'new',initial:params.get('new'),workBase:params.get('work')}); setRouteParams({new:null,work:null}); }
  }, [active,params.get('new')]);

  useEffect(() => {
    if (!active) return;
    if (!expParam) { select(null); return; }
    select(expParam);
    setOther(cmpParam);
  }, [active, expParam, cmpParam]);

  useEffect(() => {
    if (reveal && compact && data) {
      heading.current?.focus({ preventScroll: true });
      heading.current?.scrollIntoView({ block: "start" });
      setReveal(false);
    }
  }, [reveal, compact, data]);

  const directActive = pair?.some(({ experiment }) => experiment.notes?.comparison?.browser_key &&
    ["created", "queued", "running"].includes(experiment.status));
  useEffect(() => {
    if (!active || !directActive) return;
    const timer = setInterval(() => { detail.reload(); compare.reload(); experiments.reload(); }, 3500);
    return () => clearInterval(timer);
  }, [active, directActive, detail.reload, compare.reload]);

  function choose(nextId, cmp, focus = false) {
    setDetailTab('results');
    select(nextId);
    setOther(cmp);
    setReveal(focus);
    setRouteParams({ exp: nextId, cmp: cmp === "" ? NO_COMPARISON : cmp });
  }
  function reload() {
    experiments.reload();
    experimentNotes.reload();
    detail.reload();
    compare.reload();
  }
  function clearFilters() {
    search.clear();
    setDataset("");
    setLimit(PAGE_SIZE);
  }
  function created(exp, cmp) {
    setDialog(null);
    clearFilters();
    choose(exp, cmp, true);
    reload();
  }
  // 다른 화면으로 옮겨도 이 화면은 숨긴 채 남아 있으므로 active 일 때만 붙인다 (넓힌 페이지 폭이 다른 화면에 번지지 않게)
  const docked = active && noteStatus.editing && !compact && Boolean(data);
  const evidence = noteStatus.editing ? {
    runs: new Set(noteStatus.evidenceRuns),
    add: (runId) => noteHandle.current?.addRunEvidence(runId),
  } : null;

  return <section id="view-experiments" className="view-section">
    <header className="page-head"><div><ScreenTitle>{plain("experiments")}</ScreenTitle><p>설정 하나만 바꿔 같은 질문으로 채점해요.</p></div><div className="actions">
      {!overview && <Button className="btn" onClick={() => { select(null); setRouteParams({ exp: null, cmp: null }); }}>비교 목록</Button>}
      <Button id="exp-refresh" className="btn btn-quiet" onClick={reload}>새로고침</Button>
      <Button id="exp-new" className="btn btn-primary" onClick={() => setDialog({ kind: "new" })}>새 실험</Button>
    </div></header>
    {overview && <ComparisonOverview rows={comparisonRows(all, legacy.data)} search={search} ready={listReady && Boolean(legacy.data || legacy.error)}
      onOpen={({ exp, cmp }) => choose(exp, cmp, true)} onCreate={key => setDialog({ kind: "new", initial: key })}
      onRescore={work => setDialog({ kind: "new", workBase: work })} />}
    {!overview && <div className={`split${docked ? " note-docked" : ""}${empty ? " experiment-no-items" : ""}`} style={{visibility:listReady?"visible":"hidden"}}>
      <details className="experiment-switcher"><summary>다른 실험 찾기</summary>
      <section className="list-pane" aria-label="실험 목록" hidden={empty}>
        <form className="filter keep" role="search" onSubmit={(e) => e.preventDefault()}>
          <label htmlFor="exp-search" className="sr-only">실험 찾기</label>
          <SearchInput id="exp-search" search={search} placeholder="이름, 담당자, 데이터셋으로 찾기" />
          <div className="filter-row">
            <label htmlFor="exp-sort" className="sr-only">정렬</label>
            <Select id="exp-sort" value={sort} onChange={(e) => { setSort(e.target.value); setLimit(PAGE_SIZE); }}>
              <option value="recent">최신순</option><option value="hit5">Hit@5 높은 순</option><option value="name">이름순</option>
            </Select>
            <label htmlFor="exp-dataset-filter" className="sr-only">데이터셋</label>
            <Select id="exp-dataset-filter" value={dataset} onChange={(e) => { setDataset(e.target.value); setLimit(PAGE_SIZE); }}>
              <option value="">모든 데이터셋</option>{[...new Set(all.map((item) => item.dataset_name))].filter(Boolean).sort()
                .map((item) => <option key={item} value={item}>{item}</option>)}
            </Select>
          </div>
        </form>
        <p id="exp-status" className="small faint list-count" aria-busy={experimentList.loading}>
          <LoadState error={experimentList.error} retry={experiments.reload}/>
          {experimentList.data ? `${filtered.length}개 실험` : '실험 목록을 불러오고 있어요.'}
        </p>
        {hiddenSelection && <p className="small notice list-hidden">보고 있는 실험이 지금 찾기, 필터 결과에 없어요.
          {" "}<button type="button" className="link-btn" onClick={clearFilters}>필터 지우기</button></p>}
        <Button className="btn btn-quiet" aria-pressed={tree} onClick={()=>setTree(value=>!value)}>{tree?'실험 목록으로 보기':'실험 계보로 보기'}</Button>
        {tree && <ExperimentTree records={visible} all={all}/>}<div hidden={tree}>
        <SelectableList className={listReady ? 'file-list' : 'file-list experiment-list-pending'} label="실험 목록" current={id} onSelect={(key) => choose(key, null, true)}
          items={visible.map((exp) => ({
            key: exp.experiment_id, label: displayName(exp.name), error: exp.status === "failed",
            meta: <><span>{creatorLabel(exp)}  {fmtTime(exp.created_at)}</span><span className="experiment-list-story">{metricStory(exp,all.find(item=>item.experiment_id===exp.notes?.comparison?.peer)).at(-1)}</span></>,
            tags: [<StatusTag key="status" status={exp.status} />, exp.notes?.remote_sync?.score_origin === "local" && <span key="local-score" className="tag">로컬 점수</span>, noteTag(noteOf.get(exp.experiment_id))].filter(Boolean),
            bar: exp.summary?.["hit@5"] != null ? { pct: exp.summary["hit@5"] * 100, text: fmtRatio(exp.summary["hit@5"]), tip: "Hit@5" } : null,
          }))} /></div>
        {visible.length < filtered.length && <Button style={{visibility:listReady ? 'visible' : 'hidden'}} className="btn btn-quiet btn-sm more-btn" onClick={() => setLimit(limit + PAGE_SIZE)}>
          더 보기 ({filtered.length - visible.length}개 남음)</Button>}
      </section>
      </details>
      <Loading as="section" className="detail-pane" busy={detail.loading && !data}>
        <div className="detail-head with-aside experiment-detail-head" hidden={empty}>
          <div><h2 id="exp-detail-title" ref={heading} tabIndex={-1}>{displayName(data?.experiment.name) || "실험을 고르세요"}</h2>
            <p className="small faint">{data ? fmtTime(data.experiment.created_at) : '\u00a0'}</p></div>
          <div className="actions" style={{visibility:data ? 'visible' : 'hidden'}} aria-hidden={!data} inert={!data}>
            {data && <RenameButton key={id} label="실험" name={data.experiment.name}
              path={`/experiments/${encodeURIComponent(id)}/name`} maxLength={200} onSaved={reload} />}
            <Button id="exp-clone-btn" disabled={!data} className="btn btn-sm" onClick={() => setDialog({ kind: "new", base: data?.experiment })}>이 실험 기준으로 새 실험</Button>
            <details className="experiment-compare-picker"><summary>비교할 실험 변경</summary>
              <ExperimentSelect id="exp-compare-select" label="비교" value={comparisonId || ""} onChange={(value) => choose(id, value)}
                list={all} base={data?.experiment} className="exp-compare" alwaysSearch disabled={!data} />
            </details>
          </div>
        </div>
        <Status id="exp-detail-status" loading={detail.loading || compare.loading} error={detail.error || compare.error}>
          {detail.loading && !data && "불러오는 중"}
        </Status>
        <SettledContent identity={identity} ready={ready}>
        {!data && !overview && <p className="faint">비교를 불러오고 있어요.</p>}
        {data && <>
          <nav className="experiment-tabs" aria-label="실험 보기">{[['results','결과'],['notes','기록'],['analysis','상세 분석']].map(([key,label]) =>
            <Button key={key} aria-pressed={detailTab === key} onClick={()=>setDetailTab(key)}>{label}</Button>)}</nav>
          {detailTab === 'analysis' && <>
          <ExperimentInsight experiment={data.experiment} comparison={b?.experiment} onSettled={insightSettled} onSuggest={item=>setDialog({kind:'new',base:data.experiment,initial:item})}/>
          <ExperimentProgress onSettled={progressSettled} experiment={data.experiment} repeat={()=>setDialog({kind:'new',base:data.experiment,initial:'chunks'})}/>
          </>}
          {detailTab === 'results' && <>
          <ExperimentSummary experiment={pair?.[0].experiment || data.experiment} comparison={pair?.[1].experiment || b?.experiment} list={all} indexes={availableIndexes} />
          {pair && pair[0].experiment.notes?.questions && <PairedAnswers key={pair[0].experiment.experiment_id} pair={pair} changed={reload} />}
          <ResultsTable key={id} id={id} rows={data.results || []} evidence={evidence} title={pair ? `문항별 결과  ${data.experiment.name}` : undefined}
            changed={() => { detail.reload(); compare.reload(); experiments.reload(); }} />
          </>}
          {detailTab === 'notes' && <>
          <ExperimentReflection key={id} request={noteRequest} onSettled={reflectionSettled} experiment={data.experiment} version={noteVersion} onSaved={()=>setNoteVersion(n=>n+1)}/>
          {b && <NoteComparison aId={id} bId={b.experiment.experiment_id} version={noteVersion} onSettled={comparisonSettled} />}
          <ExperimentNote key={`note-${id}`} request={noteRequest} experiment={data.experiment} results={data.results || []} list={all} indexes={availableIndexes}
            onSettled={noteSettled} revision={noteVersion} onSaved={() => setNoteVersion((n) => n + 1)} dockable={!compact} dock={docked ? dock : null} visible={active} onStatus={setNoteStatus} handle={noteHandle} />
          </>}
        </>}
        </SettledContent>
      </Loading>
      {docked && <aside id="exp-note-dock" className="note-dock" ref={setDock} aria-label="결과 기록 작성" />}
    </div>}
    {dialog?.kind === "new" && <NewExperimentDialog list={all} base={dialog.base} workBase={dialog.workBase} initial={dialog.initial} close={() => setDialog(null)} created={created} />}
  </section>;
}
