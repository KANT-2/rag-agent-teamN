import { useSearchQuery } from '../lib/search.js';
import { SearchInput } from '../components/SearchInput.jsx';
import { ExperimentReflection,ExperimentTree } from '../components/ExperimentReflection.jsx';
import { ExperimentInsight } from '../components/ExperimentInsight.jsx';
import { ExperimentProgress } from '../components/ExperimentProgress.jsx';
import { ExperimentWelcome } from "./experiments/ExperimentWelcome.jsx";
import { metricStory } from "../lib/metric-story.js";
import { SettledContent } from '../components/SettledContent.jsx';
import { STARTERS } from "../lib/experiment-starters.js";
import { plain } from "../lib/glossary.js";
import { creatorLabel } from "../lib/format.js";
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

const PAGE_SIZE = 50;
const NO_COMPARISON = "none";
const comparisonParam = (params) => params.get("cmp") === NO_COMPARISON ? "" : params.get("cmp");
const NOTE_IDLE = { editing: false, evidenceRuns: [] };

/** 목록 한 줄에 붙이는 사람 기록 요약 */
function noteTag(note) {
  if (!note) return null;
  const parts = [note.verdict && VERDICTS[note.verdict], note.decision && DECISIONS[note.decision]].filter(Boolean);
  return <span key="note" className="list-note">기록{parts.length ? ` ${parts.join("·")}` : " 있음"}</span>;
}

const smoothScroll = () => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

/** 긴 상세 화면에서 구역으로 바로 옮겨 가는 줄. 키보드·화면 읽기 사용자도 따라가게 초점도 옮긴다. */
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
  // 고른 실험이 없으면 가장 최근 실험을 보여 준다 (찾기·필터를 바꿀 때마다 상세가 바뀌지 않게 전체 목록 기준)
  const id = selection || all[0]?.experiment_id;
  // 필터를 지우면 다시 보이는 경우만 알린다 (없는 실험 ID 로 들어온 경우는 필터와 상관없다)
  const hiddenSelection = Boolean(id && all.some((exp) => exp.experiment_id === id) && !filtered.some((exp) => exp.experiment_id === id));
  const detail = useAsync((signal) => api(`/experiments/${encodeURIComponent(id)}`, { signal }),
    [id, finished], { enabled: Boolean(active && id) });
  const data = detail.data?.experiment.experiment_id === id ? detail.data : null;
  const noteRequest=useAsync(signal=>api(`/experiments/${encodeURIComponent(id)}/note`,{signal}),
    [id,data?.experiment.status,data?.experiment.active_attempt,noteVersion],{enabled:Boolean(active && data)});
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
  const listReady=Boolean((experimentList.data || experimentList.error) && (notesRequest.data || notesRequest.error));
  const empty=Boolean(experimentList.data && !all.length);
  const metadataReady=Boolean(indexesRequest.data || indexesRequest.error);
  const ready=listReady && metadataReady && Boolean(legacy.data || legacy.error) && (!id || detail.error || Boolean(data &&
    (!comparisonId || comparisonId===id || b || compare.error) && noteSettledFor===identity && ['insight','progress','reflection'].every(key=>learningSettled[key]===identity) &&
    (!b || comparisonSettledFor===identity)));

  const expParam = params.get("exp");
  const cmpParam = comparisonParam(params);
  useEffect(() => {
    if (active && params.get('new') && params.get('new')!=='repeat') { setDialog({kind:'new',initial:params.get('new'),workBase:params.get('work')}); setRouteParams({new:null,work:null}); }
  }, [active,params.get('new')]);

  useEffect(() => {
    if (!active || !expParam) return;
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
    <header className="page-head"><div><ScreenTitle>{plain("experiments")}</ScreenTitle><p>설정 하나를 바꿔 같은 질문으로 채점해요. 어느 쪽이 더 잘 찾는지 알 수 있어요.</p></div><div className="actions">
      <Button id="exp-refresh" className="btn btn-quiet" onClick={reload}>새로고침</Button>
      <Button id="exp-new" className="btn btn-primary" onClick={() => setDialog({ kind: "new" })}>새 실험</Button>
    </div></header>
    <details className="legacy-comparison-disclosure"><summary>이전 작업에서 했던 비교 보기</summary><section aria-label="작업에서 했던 비교" className="legacy-comparisons">{legacy.data?.length===0 && <p>이전 작업 비교가 아직 없어요. 새 실험을 만들면 같은 질문으로 설정을 비교할 수 있어요.</p>}{legacy.data?.length>0 && <><h2>작업에서 했던 비교</h2><p>이전 A/B 결과는 작업 원문으로 연결해요. 새 비교는 비교 실험에서 이어가요.</p><ul>{legacy.data.map(pair=><li key={pair.work_id}><strong>{pair.name.replace(/ · 비교 B$/,"")}</strong><span className="small"> · {creatorLabel(pair)} · {fmtTime(pair.updated_at)}</span><div className="actions"><a href={`/rag-work?work=${encodeURIComponent(pair.baseline_id)}`}>비교 전 결과</a><a href={`/rag-work?work=${encodeURIComponent(pair.work_id)}`}>바꾼 결과</a><Button onClick={()=>setDialog({kind:"new",workBase:pair.work_id})}>비교 실험으로 이어가기</Button></div></li>)}</ul></>}</section></details>
    <div className={`split${docked ? " note-docked" : ""}${empty ? " experiment-no-items" : ""}`} style={{visibility:listReady?"visible":"hidden"}}>
      <section className="list-pane" aria-label="실험 목록" hidden={empty}>
        <a className="small" href="/jobs">진행 상황은 작업 큐에서 봐요 →</a>
        <form className="filter keep" role="search" onSubmit={(e) => e.preventDefault()}>
          <label htmlFor="exp-search" className="sr-only">실험 찾기</label>
          <SearchInput id="exp-search" search={search} placeholder="이름·담당자·데이터셋으로 찾기" />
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
        {hiddenSelection && <p className="small notice list-hidden">보고 있는 실험이 지금 찾기·필터 결과에 없어요.
          {" "}<button type="button" className="link-btn" onClick={clearFilters}>필터 지우기</button></p>}
        <Button className="btn btn-quiet" aria-pressed={tree} onClick={()=>setTree(value=>!value)}>{tree?'실험 목록으로 보기':'실험 계보로 보기'}</Button>
        {tree && <ExperimentTree records={visible} all={all}/>}<div hidden={tree}>
        <SelectableList className={listReady ? 'file-list' : 'file-list experiment-list-pending'} label="실험 목록" current={id} onSelect={(key) => choose(key, null, true)}
          items={visible.map((exp) => ({
            key: exp.experiment_id, label: exp.name, error: exp.status === "failed",
            meta: <><span>{creatorLabel(exp)} · {fmtTime(exp.created_at)}</span><span className="experiment-list-story">{metricStory(exp,all.find(item=>item.experiment_id===exp.notes?.comparison?.peer)).at(-1)}</span></>,
            tags: [<StatusTag key="status" status={exp.status} />, exp.notes?.remote_sync?.score_origin === "local" && <span key="local-score" className="tag">로컬 점수</span>, noteTag(noteOf.get(exp.experiment_id))].filter(Boolean),
            bar: exp.summary?.["hit@5"] != null ? { pct: exp.summary["hit@5"] * 100, text: fmtRatio(exp.summary["hit@5"]), tip: "Hit@5" } : null,
          }))} /></div>
        {visible.length < filtered.length && <Button style={{visibility:listReady ? 'visible' : 'hidden'}} className="btn btn-quiet btn-sm more-btn" onClick={() => setLimit(limit + PAGE_SIZE)}>
          더 보기 ({filtered.length - visible.length}개 남음)</Button>}
      </section>
      <Loading as="section" className="detail-pane" busy={detail.loading && !data}>
        <div className="detail-head with-aside experiment-detail-head" hidden={empty}>
          <div><h2 id="exp-detail-title" ref={heading} tabIndex={-1}>{data?.experiment.name || "실험을 고르세요"}</h2>
            <p className="small faint">{data ? fmtTime(data.experiment.created_at) : '\u00a0'}</p></div>
          <div className="actions" style={{visibility:data ? 'visible' : 'hidden'}} aria-hidden={!data} inert={!data}>
            <Button id="exp-clone-btn" disabled={!data} className="btn btn-sm" onClick={() => setDialog({ kind: "new", base: data?.experiment })}>이 실험 기준으로 새 실험</Button>
            <ExperimentSelect id="exp-compare-select" label="비교" value={comparisonId || ""} onChange={(value) => choose(id, value)}
              list={all} base={data?.experiment} className="exp-compare" alwaysSearch disabled={!data} />
          </div>
        </div>
        <Status id="exp-detail-status" loading={detail.loading || compare.loading} error={detail.error || compare.error}>
          {detail.loading && !data && "불러오는 중"}
        </Status>
        <SettledContent identity={identity} ready={ready}>
        {!data && <>{legacy.data?.length>0 && <section className="legacy-comparisons" aria-label="이전 비교 결과"><h2>작업에서 했던 비교 {legacy.data.length}개</h2><p>기존 결과는 그대로 열어 보고, 새 비교는 비교 실험에서 이어가요.</p><ul>{legacy.data.map(pair=><li key={pair.work_id}><strong>{pair.name.replace(/ · 비교 B$/,"")}</strong><span className="small faint"> · {creatorLabel(pair)} · {fmtTime(pair.updated_at)}</span><div className="actions"><a href={`/rag-work?work=${encodeURIComponent(pair.baseline_id)}`}>비교 전 결과</a><a href={`/rag-work?work=${encodeURIComponent(pair.work_id)}`}>바꾼 결과</a><Button onClick={()=>setDialog({kind:'new',workBase:pair.work_id})}>비교 실험으로 이어가기</Button></div></li>)}</ul></section>}<ExperimentWelcome create={key=>setDialog({kind:"new",initial:key})}/></>}
        {data && <>
          <SectionNav sections={[["exp-summary-grid", "요약"], b && ["exp-note-compare", "기록 비교"], ["exp-note", "결과 기록"],
            pair && ["exp-paired-answers", "답변 비교"], data.results?.length > 0 && ["exp-results-wrap", "문항별 결과"]]} />
          <ExperimentInsight experiment={data.experiment} comparison={b?.experiment} onSettled={insightSettled} onSuggest={item=>setDialog({kind:'new',base:data.experiment,initial:item})}/>
          <ExperimentReflection key={id} request={noteRequest} onSettled={reflectionSettled} experiment={data.experiment} version={noteVersion} onSaved={()=>setNoteVersion(n=>n+1)}/>
          <ExperimentProgress onSettled={progressSettled} experiment={data.experiment} repeat={()=>setDialog({kind:'new',base:data.experiment,initial:'chunks'})}/>
          <ExperimentSummary experiment={data.experiment} comparison={b?.experiment} list={all} indexes={availableIndexes} />
          {b && <NoteComparison aId={id} bId={b.experiment.experiment_id} version={noteVersion} onSettled={comparisonSettled} />}
          <ExperimentNote key={`note-${id}`} request={noteRequest} experiment={data.experiment} results={data.results || []} list={all} indexes={availableIndexes}
            onSettled={noteSettled} revision={noteVersion} onSaved={() => setNoteVersion((n) => n + 1)} dockable={!compact} dock={docked ? dock : null} visible={active} onStatus={setNoteStatus} handle={noteHandle} />
          {pair && pair[0].experiment.notes?.questions && <PairedAnswers key={pair[0].experiment.experiment_id} pair={pair} changed={reload} />}
          <ResultsTable key={id} id={id} rows={data.results || []} evidence={evidence} title={pair ? `문항별 결과 · ${data.experiment.name}` : undefined}
            changed={() => { detail.reload(); compare.reload(); experiments.reload(); }} />
        </>}
        </SettledContent>
      </Loading>
      {docked && <aside id="exp-note-dock" className="note-dock" ref={setDock} aria-label="결과 기록 작성" />}
    </div>
    {dialog?.kind === "new" && <NewExperimentDialog list={all} base={dialog.base} workBase={dialog.workBase} initial={dialog.initial} close={() => setDialog(null)} created={created} />}
  </section>;
}
