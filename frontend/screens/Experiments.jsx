import { useEffect, useRef, useState } from "react";
import { Button, Empty, Loading, LoadState, Row, ScreenTitle, SelectableList, Status, StatusTag } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { fmtRatio, fmtTime } from "../lib/format.js";
import { useAsync, useCompactLayout } from "../lib/hooks.js";
import { jobProgress, useJobs } from "../lib/jobs.js";
import { JOB_KIND_LABELS } from "../lib/labels.js";
import { experimentNotes, experiments, indexes } from "../lib/resources.js";
import { setRouteParams, useRoute } from "../lib/router.js";
import { ComparisonDialog, DatasetDialog } from "./experiments/ExperimentDialogs.jsx";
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

const ACTIVE_JOB = ["queued", "running"];
const smoothScroll = () => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

/** 진행 중인 작업이 있으면 펼쳐 두고, 없으면 접어 목록을 가리지 않는다. */
function JobQueue({ jobs, request }) {
  const running = jobs.filter((job) => ACTIVE_JOB.includes(job.status)).length;
  const [open, setOpen] = useState(null);
  const auto = running > 0;
  // 사람이 직접 열고 닫은 것만 기억한다 (진행 중이라 자동으로 펼친 것까지 기억하면 작업이 끝나도 계속 열려 있다)
  return <details className="job-queue" open={open ?? auto}
    onToggle={(e) => { if (open !== null || e.currentTarget.open !== auto) setOpen(e.currentTarget.open); }}>
    <summary className="sub-label list-sub"><h2>작업 큐 <span className="faint">{running ? `· 진행 중 ${running}` : jobs.length ? `· 최근 ${jobs.length}` : ""}</span></h2></summary>
    <LoadState loading={request.loading && !jobs.length} error={request.error} retry={request.reload}>
      작업을 불러오는 중입니다.
    </LoadState>
    {jobs.length > 0 ? <ul id="exp-jobs-list" className="rows compact">{jobs.map((job) => {
      const progress = job.status === "running" && jobProgress(job.progress);
      return <Row key={job.job_id} title={JOB_KIND_LABELS[job.kind] || job.kind} tip={job.job_id} status={job.status}
        meta={[fmtTime(job.created_at), job.error || job.progress?.message].filter(Boolean).join(" · ")}
        bar={progress ? { pct: progress.done / progress.total * 100, tip: `${progress.done}/${progress.total} 진행` } : null} />;
    })}</ul> : request.data && !request.loading && !request.error && <Empty>작업이 없습니다.</Empty>}
  </details>;
}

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
  const { data: noteList = [] } = experimentNotes.use();
  const noteOf = new Map(noteList.map((note) => [note.experiment_id, note]));
  const [noteVersion, setNoteVersion] = useState(0);
  const { data: availableIndexes = [] } = indexes.use();
  const { finished, active: activeJobs } = useJobs();
  const jobs = useAsync((signal) => api("/jobs", { signal, query: { limit: 12 } }),
    [finished], { enabled: active });
  const [selection, select] = useState(params.get("exp"));
  const [other, setOther] = useState(comparisonParam(params));
  const [search, setSearch] = useState("");
  const [dataset, setDataset] = useState("");
  const [sort, setSort] = useState("recent");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [dialog, setDialog] = useState(null);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState("");
  const [importMessage, setImportMessage] = useState("");
  const [reveal, setReveal] = useState(false);
  const compact = useCompactLayout();
  const heading = useRef(null);
  // 결과 기록 편집: 넓은 화면에서는 폼을 오른쪽 고정 패널(dock)로 빼 결과 표를 보면서 쓴다
  const [noteStatus, setNoteStatus] = useState(NOTE_IDLE);
  const [dock, setDock] = useState(null);
  const noteHandle = useRef(null);

  const query = search.trim().toLocaleLowerCase();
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
  const comparisonId = other === "" ? "" : other || data?.experiment.notes?.comparison?.peer;
  const compare = useAsync((signal) => api(`/experiments/${encodeURIComponent(comparisonId)}`, { signal }),
    [comparisonId, finished], { enabled: Boolean(active && comparisonId && comparisonId !== id) });
  const b = compare.data?.experiment.experiment_id === comparisonId && comparisonId !== id ? compare.data : null;
  const peer = data?.experiment.notes?.comparison;
  const pair = data && b && peer?.peer === b.experiment.experiment_id
    ? (peer.position === 0 ? [data, b] : [b, data]) : null;

  const expParam = params.get("exp");
  const cmpParam = comparisonParam(params);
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
  async function registerParsingResults(load) {
    setImportBusy(true);
    setImportError("");
    setImportMessage("");
    try {
      const result = await load();
      const count = result.created?.length || 0;
      setImportMessage(count ? String(count) + "개 파싱 결과가 실험 목록에 등록됐습니다." : "기존 파싱 결과가 이미 등록되어 있습니다.");
      experiments.reload();
      if (result.experiment_ids?.length) choose(result.experiment_ids[0], "", true);
    } catch (error) {
      setImportError(error.message || String(error));
    } finally {
      setImportBusy(false);
    }
  }

  async function importJsonFile(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    await registerParsingResults(async () => {
      if (file.size > 1_000_000) throw new Error("1MB 이하의 metrics.json 파일을 선택하세요.");
      const metrics = JSON.parse(await file.text());
      return api("/experiments/import-parsing", {
        method: "POST", body: { metrics, source: file.name },
      });
    });
  }

  function reload() {
    experiments.reload();
    experimentNotes.reload();
    jobs.reload();
    detail.reload();
    compare.reload();
  }
  function clearFilters() {
    setSearch("");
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
  const queue = new Map((jobs.data || []).map((job) => [job.job_id, job]));
  for (const job of activeJobs) queue.set(job.job_id, job);
  const recentJobs = [...queue.values()].sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));

  return <section id="view-experiments" className="view-section">
    <header className="page-head"><ScreenTitle>실험</ScreenTitle><div className="actions">
      <Button id="exp-refresh" className="btn btn-quiet" onClick={reload}>새로고침</Button>
      <Button id="exp-import-local-parsing" className="btn btn-sm" busy={importBusy} disabled={importBusy}
        onClick={() => registerParsingResults(() => api("/experiments/import-parsing-local", { method: "POST" }))}>저장된 파싱 결과 연결</Button>
      <label className="inline-label small" htmlFor="exp-import-metrics">metrics.json 가져오기
        <input id="exp-import-metrics" type="file" accept=".json,application/json" disabled={importBusy}
          onChange={importJsonFile} />
      </label>
      <Button id="exp-toggle-dataset" onClick={() => setDialog({ kind: "dataset" })}>새 데이터셋 실험</Button>
      <Button id="exp-toggle-create" className="btn btn-primary" onClick={() => setDialog({ kind: "comparison" })}>새 비교 실험</Button>
    </div></header>
    {importError && <p role="alert" className="notice">{importError}</p>}
    {importMessage && <p role="status" className="notice">{importMessage}</p>}
    <div className={`split${docked ? " note-docked" : ""}`}>
      <section className="list-pane" aria-label="실험 목록">
        <JobQueue jobs={recentJobs} request={jobs} />
        <form className="filter keep" role="search" onSubmit={(e) => e.preventDefault()}>
          <label htmlFor="exp-search" className="sr-only">실험 찾기</label>
          <input id="exp-search" type="search" placeholder="이름·담당자·데이터셋으로 찾기" value={search}
            onChange={(e) => { setSearch(e.target.value); setLimit(PAGE_SIZE); }} />
          <div className="filter-row">
            <label htmlFor="exp-sort" className="sr-only">정렬</label>
            <select id="exp-sort" value={sort} onChange={(e) => { setSort(e.target.value); setLimit(PAGE_SIZE); }}>
              <option value="recent">최신순</option><option value="hit5">Hit@5 높은 순</option><option value="name">이름순</option>
            </select>
            <label htmlFor="exp-dataset-filter" className="sr-only">데이터셋</label>
            <select id="exp-dataset-filter" value={dataset} onChange={(e) => { setDataset(e.target.value); setLimit(PAGE_SIZE); }}>
              <option value="">모든 데이터셋</option>{[...new Set(all.map((item) => item.dataset_name))].filter(Boolean).sort()
                .map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </div>
        </form>
        <div id="exp-status">
          <LoadState loading={!experimentList.data && (experimentList.loading || !experimentList.error)}
            error={experimentList.error} retry={experiments.reload}>실험을 불러오는 중입니다.</LoadState>
        </div>
        {experimentList.data && <p className="small faint list-count">{filtered.length}개 실험</p>}
        {hiddenSelection && <p className="small notice list-hidden">보고 있는 실험이 지금 찾기·필터 결과에 없습니다.
          {" "}<button type="button" className="link-btn" onClick={clearFilters}>필터 지우기</button></p>}
        <SelectableList label="실험 목록" current={id} onSelect={(key) => choose(key, null, true)}
          items={visible.map((exp) => ({
            key: exp.experiment_id, label: exp.name, error: exp.status === "failed",
            meta: `${exp.dataset_name} · ${exp.owner} · ${fmtTime(exp.created_at)}`,
            tags: [exp.status !== "done" && <StatusTag key="status" status={exp.status} />, noteTag(noteOf.get(exp.experiment_id))].filter(Boolean),
            bar: exp.summary?.["hit@5"] != null ? { pct: exp.summary["hit@5"] * 100, text: fmtRatio(exp.summary["hit@5"]), tip: "Hit@5" } : null,
          }))} />
        {visible.length < filtered.length && <Button className="btn btn-quiet btn-sm more-btn" onClick={() => setLimit(limit + PAGE_SIZE)}>
          더 보기 ({filtered.length - visible.length}개 남음)</Button>}
      </section>
      <Loading as="section" className="detail-pane" busy={detail.loading && !data}>
        <div className="detail-head with-aside">
          <div><h2 id="exp-detail-title" ref={heading} tabIndex={-1} data-tip={id}>{data?.experiment.name || "실험을 고르세요"}</h2>
            {data && <p className="small faint">{fmtTime(data.experiment.created_at)}</p>}</div>
          {data && <div className="actions">
            <Button id="exp-clone-btn" className="btn btn-sm" onClick={() => setDialog({ kind: "dataset", clone: data.experiment })}>이 설정으로 복제</Button>
            <ExperimentSelect id="exp-compare-select" label="비교" value={comparisonId || ""} onChange={(value) => choose(id, value)}
              list={all} base={data.experiment} className="inline-label exp-compare" />
          </div>}
        </div>
        <Status id="exp-detail-status" loading={detail.loading || compare.loading} error={detail.error || compare.error}>
          {detail.loading && !data && "불러오는 중"}
        </Status>
        {data && <>
          <SectionNav sections={[["exp-summary-grid", "요약"], b && ["exp-note-compare", "기록 비교"], ["exp-note", "결과 기록"],
            pair && ["exp-paired-answers", "답변 비교"], data.results?.length > 0 && ["exp-results-wrap", "문항별 결과"]]} />
          <ExperimentSummary experiment={data.experiment} comparison={b?.experiment} list={all} indexes={availableIndexes} />
          {b && <NoteComparison aId={id} bId={b.experiment.experiment_id} version={noteVersion} />}
          <ExperimentNote key={`note-${id}`} experiment={data.experiment} results={data.results || []} list={all} indexes={availableIndexes}
            onSaved={() => setNoteVersion((n) => n + 1)} dockable={!compact} dock={docked ? dock : null} visible={active} onStatus={setNoteStatus} handle={noteHandle} />
          {pair && <PairedAnswers key={pair[0].experiment.experiment_id} pair={pair} changed={reload} />}
          <ResultsTable key={id} id={id} rows={data.results || []} evidence={evidence} title={pair ? `문항별 결과 · ${data.experiment.name}` : undefined}
            changed={() => { detail.reload(); compare.reload(); experiments.reload(); }} />
        </>}
      </Loading>
      {docked && <aside id="exp-note-dock" className="note-dock" ref={setDock} aria-label="결과 기록 작성" />}
    </div>
    {dialog?.kind === "dataset" && <DatasetDialog list={all} clone={dialog.clone} close={() => setDialog(null)} created={created} />}
    {dialog?.kind === "comparison" && <ComparisonDialog close={() => setDialog(null)} created={created} />}
  </section>;
}
