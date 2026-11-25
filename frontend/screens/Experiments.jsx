import { useEffect, useRef, useState } from "react";
import { Button, Empty, Loading, LoadState, Row, ScreenTitle, SelectableList, Status } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { fmtRatio, fmtTime } from "../lib/format.js";
import { useAsync, useCompactLayout } from "../lib/hooks.js";
import { jobProgress, useJobs } from "../lib/jobs.js";
import { JOB_KIND_LABELS, statusLabel } from "../lib/labels.js";
import { experimentNotes, experiments, indexes } from "../lib/resources.js";
import { setRouteParams, useRoute } from "../lib/router.js";
import { ComparisonDialog, DatasetDialog } from "./experiments/ExperimentDialogs.jsx";
import { DECISIONS, ExperimentNote, NoteComparison, VERDICTS } from "./experiments/ExperimentNotes.jsx";
import { ExperimentSummary, PairedAnswers, ResultsTable } from "./experiments/ExperimentResults.jsx";

const PAGE_SIZE = 50;
const NO_COMPARISON = "none";
const comparisonParam = (params) => params.get("cmp") === NO_COMPARISON ? "" : params.get("cmp");

/** 목록 한 줄에 붙이는 사람 기록 요약 */
function noteMeta(note) {
  if (!note) return "";
  const parts = [note.verdict && VERDICTS[note.verdict], note.decision && DECISIONS[note.decision]].filter(Boolean);
  return ` · 기록${parts.length ? `: ${parts.join("·")}` : " 있음"}`;
}

function JobQueue({ jobs, request }) {
  return <section aria-label="작업 큐">
    <h2 className="sub-label list-sub">작업 큐</h2>
    <LoadState loading={request.loading && !jobs.length} error={request.error} retry={request.reload}>
      작업을 불러오는 중입니다.
    </LoadState>
    {jobs.length > 0 ? <ul id="exp-jobs-list" className="rows compact">{jobs.map((job) => {
      const progress = job.status === "running" && jobProgress(job.progress);
      return <Row key={job.job_id} title={JOB_KIND_LABELS[job.kind] || job.kind} tip={job.job_id} status={job.status}
        meta={[fmtTime(job.created_at), job.error || job.progress?.message].filter(Boolean).join(" · ")}
        bar={progress ? { pct: progress.done / progress.total * 100, tip: `${progress.done}/${progress.total} 진행` } : null} />;
    })}</ul> : request.data && !request.loading && !request.error && <Empty>작업이 없습니다.</Empty>}
  </section>;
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

  const query = search.trim().toLocaleLowerCase();
  const filtered = all.filter((item) => (!dataset || item.dataset_name === dataset) &&
    [item.name, item.owner, item.dataset_name].some((text) => text?.toLocaleLowerCase().includes(query)));
  if (sort === "name") filtered.sort((a, b) => a.name.localeCompare(b.name, "ko"));
  if (sort === "hit5") filtered.sort((a, b) => (b.summary?.["hit@5"] ?? -1) - (a.summary?.["hit@5"] ?? -1));
  const visible = filtered.slice(0, limit);
  const id = selection || filtered[0]?.experiment_id;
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
  function created(exp, cmp) {
    setDialog(null);
    setSearch("");
    setDataset("");
    choose(exp, cmp, true);
    reload();
  }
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
    <div className="split">
      <section className="list-pane" aria-label="실험 목록">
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
        <SelectableList label="실험 목록" current={id} onSelect={(key) => choose(key, null, true)}
          items={visible.map((exp) => ({
            key: exp.experiment_id, label: exp.name, error: exp.status === "failed",
            meta: `${statusLabel(exp.status)} · ${exp.dataset_name} · ${exp.owner} · ${fmtTime(exp.created_at)}${noteMeta(noteOf.get(exp.experiment_id))}`,
            bar: exp.summary?.["hit@5"] != null ? { pct: exp.summary["hit@5"] * 100, text: fmtRatio(exp.summary["hit@5"]), tip: "Hit@5" } : null,
          }))} />
        {visible.length < filtered.length && <Button className="btn btn-quiet btn-sm more-btn" onClick={() => setLimit(limit + PAGE_SIZE)}>더 보기</Button>}
        <JobQueue jobs={recentJobs} request={jobs} />
      </section>
      <Loading as="section" className="detail-pane" busy={detail.loading && !data}>
        <div className="detail-head with-aside">
          <div><h2 id="exp-detail-title" ref={heading} tabIndex={-1} data-tip={id}>{data?.experiment.name || "실험을 고르세요"}</h2>
            {data && <p className="small faint">{fmtTime(data.experiment.created_at)}</p>}</div>
          {data && <div className="actions">
            <Button id="exp-clone-btn" className="btn btn-sm" onClick={() => setDialog({ kind: "dataset", clone: data.experiment })}>이 설정으로 복제</Button>
            <label className="inline-label">비교<select id="exp-compare-select" value={comparisonId || ""} onChange={(e) => choose(id, e.target.value)}>
              <option value="">없음</option>
              {all.filter((exp) => exp.experiment_id !== id).map((exp) =>
                <option key={exp.experiment_id} value={exp.experiment_id}>{exp.name} · {exp.dataset_name}</option>)}
            </select></label>
          </div>}
        </div>
        <Status id="exp-detail-status" loading={detail.loading || compare.loading} error={detail.error || compare.error}>
          {detail.loading && !data && "불러오는 중"}
        </Status>
        {data && <>
          <ExperimentSummary experiment={data.experiment} comparison={b?.experiment} list={all} indexes={availableIndexes} />
          {b && <NoteComparison aId={id} bId={b.experiment.experiment_id} version={noteVersion} />}
          <ExperimentNote key={`note-${id}`} experiment={data.experiment} results={data.results || []} list={all} indexes={availableIndexes}
            onSaved={() => setNoteVersion((n) => n + 1)} />
          {pair ? <PairedAnswers key={pair[0].experiment.experiment_id} pair={pair} changed={reload} />
            : <ResultsTable key={id} id={id} rows={data.results || []} changed={() => { detail.reload(); compare.reload(); experiments.reload(); }} />}
        </>}
      </Loading>
    </div>
    {dialog?.kind === "dataset" && <DatasetDialog list={all} clone={dialog.clone} close={() => setDialog(null)} created={created} />}
    {dialog?.kind === "comparison" && <ComparisonDialog close={() => setDialog(null)} created={created} />}
  </section>;
}
