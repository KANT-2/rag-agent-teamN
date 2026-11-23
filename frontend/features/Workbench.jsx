import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { apiRequest, compactLayout, confirmDialog, navigate, parseHash, setRouteParams } from "./browser.js";
import { openNamedStageSetting, stageSettingSummary, STAGE_SETTING_LABELS } from "./data.js";
import { comparisonSettingPicker } from "./experiments.js";
import { ensureOperators } from "./pipeline.js";
import { McpConnections } from "./McpConnections.jsx";
import { mountStageEditor } from "./stage-editor.js";
import { PdfLink, WorkResultPanel, WORK_EVIDENCE_STAGES } from "./WorkResults.jsx";
import { fetchWorkResult, workHref, workJobActive, workJobText, workPath, WORK_PAGE_SIZE } from "./work-api.js";

const POLL_INTERVAL = 1200;

function Status({ id, error = "" }) {
  return <p id={id} className={`status-text${error ? " error" : ""}`} role="status">{error}</p>;
}

function Spinner({ id, children }) {
  return (
    <div id={id} className="work-result-loading" role="status">
      <span className="job-spinner" aria-hidden="true" />
      <span className="small faint">{children}</span>
    </div>
  );
}

function useWorkList() {
  const [state, setState] = useState({ data: [], error: "" });
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function load() {
      try {
        const data = await apiRequest("/rag-work", { signal: controller.signal });
        if (controller.signal.aborted) return;
        setState({ data, error: "" });
        if (data.some(({ job }) => workJobActive(job))) timer = setTimeout(load, POLL_INTERVAL);
      } catch (error) {
        if (!controller.signal.aborted) setState((old) => ({ ...old, error: error.message }));
      }
    }
    load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);
  return state;
}

function WorkList({ catalog }) {
  const { data, error } = useWorkList();
  const [busy, setBusy] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const documents = catalog?.documents || [];
  async function create(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setSubmitError("");
    try {
      const work = await apiRequest("/rag-work", { method: "POST", body: Object.fromEntries(fields) });
      if (parseHash().view === "rag-work" && !parseHash().params.has("work")) {
        navigate("rag-work", { work: work.work_id, stage: "parse" });
      }
    } catch (failure) {
      setSubmitError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <header className="page-head"><h1 id="work-title" tabIndex={-1}>단계별 RAG 작업</h1></header>
      <Status id="work-status" error={submitError || error} />
      <div id="work-start" className="two-col">
        <section className="block">
          <h2>새 작업</h2>
          <form id="work-create" className="form-stack" onSubmit={create}>
            <label className="field">PDF
              <select id="work-source" name="source_file" required>
                {documents.map((name) => <option key={name} value={name}>{name}</option>)}
              </select>
            </label>
            <label className="field">질문
              <textarea id="work-question" name="question" rows={3} maxLength={2000} required />
            </label>
            <label className="field">작업 이름
              <input id="work-name" name="name" maxLength={120} placeholder="비우면 질문을 이름으로 사용" />
            </label>
            <div className="actions">
              <button id="work-create-submit" className="btn btn-primary" type="submit" disabled={busy || !documents.length}>작업 시작</button>
            </div>
          </form>
        </section>
        <section className="block">
          <h2>내 작업</h2>
          <ul id="work-list" className="rows">
            {data.map((work) => (
              <li key={work.work_id}>
                <a href={workHref(work.work_id)} className="work-list-link">
                  <strong>{work.name}</strong>
                  <span className="small faint">{work.source_file} · {work.completed.length}/{catalog?.workflow.length} 단계</span>
                  {work.job && <span className="small">{workJobText(work.job)}{workJobActive(work.job) &&
                    <span className="work-job-dots" aria-hidden="true" />}</span>}
                  {work.comparison && <span className="small faint">A 기준 · {work.comparison.name}</span>}
                </a>
              </li>
            ))}
            {!data.length && <li className="faint">아직 시작한 작업이 없습니다.</li>}
          </ul>
        </section>
      </div>
    </>
  );
}

function useWork(workId) {
  const [work, setWork] = useState(null);
  const [settings, setSettings] = useState([]);
  const [error, setError] = useState("");
  const [settingsError, setSettingsError] = useState("");
  const [operatorError, setOperatorError] = useState("");
  const [operatorsReady, setOperatorsReady] = useState(false);
  const active = workJobActive(work?.job);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest(workPath(workId), { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setWork(data);
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    apiRequest("/stage-settings", { signal: controller.signal }).then((saved) => {
      if (!controller.signal.aborted) setSettings(saved.settings);
    }).catch((failure) => {
      if (!controller.signal.aborted) setSettingsError(failure.message);
    });
    ensureOperators().then(() => {
      if (!controller.signal.aborted) setOperatorsReady(true);
    }).catch((failure) => {
      if (!controller.signal.aborted) setOperatorError(failure.message);
    });
    return () => controller.abort();
  }, [workId]);

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let timer;
    async function poll() {
      try {
        const data = await apiRequest(workPath(workId), { signal: controller.signal });
        if (controller.signal.aborted) return;
        setWork(data);
        if (!workJobActive(data.job)) return;
      } catch {
        if (controller.signal.aborted) return;
      }
      timer = setTimeout(poll, POLL_INTERVAL);
    }
    timer = setTimeout(poll, POLL_INTERVAL);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [active, workId]);

  return { work, setWork, settings, setSettings, error, settingsError, operatorError, operatorsReady };
}

function useWorkResult(work, stage, page, offset) {
  const [response, setResponse] = useState(null);
  const [retry, setRetry] = useState(0);
  const identity = stage && JSON.stringify([work.work_id, stage.key]);
  const query = identity && JSON.stringify([identity, work.revision, page, offset, retry]);
  useEffect(() => {
    if (!query) return;
    const controller = new AbortController();
    const requestedRoute = location.hash;
    setResponse((prior) => prior?.identity === identity ? { ...prior, error: "" } : null);
    fetchWorkResult(work.work_id, stage.key, offset, page, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        if (location.hash !== requestedRoute) return;
        const pdf = data.detail.result?.pdf || data.detail.baseline?.pdf;
        setRouteParams({ stage: stage.key, page: pdf?.page, offset: data.offset || null });
        setResponse({ ...data, identity, query, error: "" });
      })
      .catch((failure) => {
        if (controller.signal.aborted) return;
        setResponse((prior) => ({
          ...(prior?.identity === identity ? prior : {}),
          identity, query, error: failure.message,
        }));
      });
    return () => controller.abort();
  }, [query]);

  return { ...(response?.identity === identity ? response : null),
    loading: Boolean(query && response?.query !== query), retry: () => setRetry((count) => count + 1) };
}

function WorkJobStatus({ job, submitting, cancelling, cancel, error }) {
  const busy = submitting || workJobActive(job);
  const message = submitting ? "실행을 요청하는 중" : job ? workJobText(job) : "";
  const invalidated = job?.invalidated?.length
    ? ` · 다시 실행할 단계 ${job.invalidated.map((key) => STAGE_SETTING_LABELS[key]).join(", ")}` : "";
  if (!message && !error) return null;
  return (
    <section id="work-job" className="work-job" aria-label="단계 실행 상태">
      {busy && <span id="work-job-spinner" className="job-spinner" aria-hidden="true" />}
      <p id="work-job-status" role="status">
        <span id="work-job-message" className={`status-text${job?.status === "failed" && !submitting ? " error" : ""}`}>
          {message}{!submitting && invalidated}
        </span>
        {busy && <span className="work-job-dots" aria-hidden="true" />}
      </p>
      {workJobActive(job) && <button id="work-job-cancel" type="button" className="btn btn-sm"
        disabled={cancelling || Boolean(job.cancel_requested)} onClick={cancel}>
        {job.cancel_requested ? "취소 중" : "실행 취소"}
      </button>}
      <Status id="work-job-error" error={error} />
    </section>
  );
}

function PdfNavigation({ pdf, move }) {
  return (
    <form id="work-pdf-navigation" className="actions work-pdf-navigation" onSubmit={(event) => {
      event.preventDefault();
      move(event.currentTarget.elements.namedItem("page").valueAsNumber);
    }}>
      <button id="work-pdf-prev" className="btn btn-sm" type="button" disabled={pdf.page <= 1}
        onClick={() => move(pdf.page - 1)}>이전 쪽</button>
      <label>PDF <input id="work-pdf-page" key={pdf.page} name="page" type="number" min={1} max={pdf.page_count}
        defaultValue={pdf.page} step={1} required /></label>
      <span id="work-pdf-total" className="small faint">/ {pdf.page_count}쪽</span>
      <button className="btn btn-sm" type="submit">이동</button>
      <button id="work-pdf-next" className="btn btn-sm" type="button" disabled={pdf.page >= pdf.page_count}
        onClick={() => move(pdf.page + 1)}>다음 쪽</button>
    </form>
  );
}

function ResultPane({ work, stage, catalog, current, requestedOffset, loadingWork, jobStatus, compare, blocked }) {
  const { detail, offset = 0, error = "", loading, retry } = current;
  const { result, baseline, matches_baseline: matches } = detail ?? {};
  const pdf = result?.pdf || baseline?.pdf;
  const total = Math.max(result?.total || 0, baseline?.total || 0);
  const loadingResult = (loadingWork || loading) && !jobStatus.submitting && !workJobActive(jobStatus.job);
  const loadingRows = loadingResult && total > WORK_PAGE_SIZE && requestedOffset !== offset;
  const next = stage && catalog.workflow[catalog.workflow.indexOf(stage) + 1];
  const go = (page, start = 0) => {
    const href = workHref(work.work_id, stage.key, { page, offset: start });
    if (href === location.hash) {
      if (error) retry();
    } else location.hash = href;
  };
  const workId = work?.work_id;
  const source = {
    filename: work?.source_file,
    image: (page) => `/api${workPath(workId)}/pages/${page}/image`,
    goTo: go,
  };

  return (
    <section id="work-result-pane" className="block" aria-labelledby="work-result-title">
      <div className="block-head">
        <h2 id="work-result-title">실행 결과</h2>
        <div className="actions">
          <a id="work-next" className="btn btn-primary btn-sm" href={next && workHref(workId, next.key)}
            hidden={!result || !next}>다음 단계</a>
          <button id="work-compare" className="btn btn-primary btn-sm" type="button" disabled={blocked}
            hidden={!(result && !work.comparison)} onClick={compare}>이 결과로 비교 작업 만들기</button>
        </div>
      </div>
      <WorkJobStatus {...jobStatus} />
      {pdf?.page_count > 0 && <PdfNavigation pdf={pdf} move={go} />}
      {loadingResult && !loadingRows &&
        <Spinner id="work-result-loading">실행 결과를 불러오는 중입니다.</Spinner>}
      <Status id="work-result-status" error={error} />
      {error && <div className="actions"><button className="btn btn-sm" type="button" onClick={retry}>다시 불러오기</button></div>}
      <div id="work-result" className={baseline ? "work-results-pair" : undefined} aria-busy={loading || undefined}>
        {detail && baseline && <WorkResultPanel stage={stage.key} result={baseline} label="A 기준" {...{ offset, source }} />}
        {detail && <WorkResultPanel stage={stage.key} result={result}
          label={baseline ? "B 비교" : matches ? "A에서 가져온 결과" : ""} {...{ offset, source }} />}
      </div>
      {total > WORK_PAGE_SIZE && <div id="work-pagination" className="actions">
        <button id="work-prev-page" className="btn btn-sm" type="button" disabled={offset === 0}
          onClick={() => go(pdf?.page, offset - WORK_PAGE_SIZE)}>이전</button>
        <span id="work-page-note" className="small faint">{offset + 1}–{Math.min(offset + WORK_PAGE_SIZE, total)} / {total}</span>
        <button id="work-next-page" className="btn btn-sm" type="button" disabled={offset + WORK_PAGE_SIZE >= total}
          onClick={() => go(pdf?.page, offset + WORK_PAGE_SIZE)}>다음</button>
        {loadingRows && <Spinner id="work-result-loading">다음 결과를 불러오는 중입니다.</Spinner>}
      </div>}
    </section>
  );
}

function StageForm({ work, stage, catalog, detail, settings, blocked, run, error, setError }) {
  const editor = useRef(null);
  const picker = useRef(null);
  const form = useRef(null);
  const read = useRef(null);
  const [preset, setPreset] = useState(null);
  const initial = useRef(detail.config);
  const options = settings.filter((item) => item.stage === stage.key);
  const preferred = preset?.setting_id || "";
  useEffect(() => {
    const selectSaved = ({ detail: saved }) => {
      if (saved.stage === stage.key) setPreset(saved);
    };
    document.addEventListener("stage-setting-saved", selectSaved);
    return () => document.removeEventListener("stage-setting-saved", selectSaved);
  }, [stage.key]);
  useLayoutEffect(() => {
    read.current = mountStageEditor(editor.current, stage, catalog, preset?.config || initial.current);
  }, [catalog, stage, preset]);
  useLayoutEffect(() => {
    const choices = [{ value: "", name: "이 작업의 설정" }, ...options.map((item) => ({
      value: item.setting_id, name: item.name, summary: stageSettingSummary(stage.key, item.config),
    }))];
    picker.current.replaceChildren(...(options.length ? [comparisonSettingPicker("work-preset", "", "저장한 설정", choices,
      preferred, (id) => setPreset(options.find((setting) => setting.setting_id === id) ?? null))] : []));
  }, [settings, stage, preferred]);

  function readConfig() {
    document.activeElement?.blur();
    const invalid = editor.current.querySelector('[aria-invalid="true"]');
    if (invalid) {
      setError("입력한 설정 값을 확인하세요.");
      invalid.focus();
      return null;
    }
    return form.current.reportValidity() ? read.current?.() : null;
  }
  return (
    <form id="work-stage-form" ref={form} className="form-stack" onSubmit={(event) => {
      event.preventDefault();
      if (blocked || !work.ready.includes(stage.key)) return;
      const config = readConfig();
      if (config) run(config, detail.revision);
    }}>
      <div className="actions">
        <button id="work-run" className="btn btn-primary" type="submit" disabled={blocked || !work.ready.includes(stage.key)}>
          {detail.result && !detail.matches_baseline ? "이 단계 다시 실행" : "이 단계 실행"}
        </button>
        <button id="work-save" className="btn" type="button" disabled={blocked} onClick={() => {
          const config = readConfig();
          if (config) openNamedStageSetting(stage.key, config);
        }}>설정 저장</button>
      </div>
      <div id="work-presets" ref={picker} />
      <div id="work-editor" ref={editor} />
      <Status id="work-stage-status" error={error} />
    </form>
  );
}

function WorkDetail({ workId, catalog, params }) {
  const { work, setWork, settings, setSettings, error, settingsError, operatorError, operatorsReady } = useWork(workId);
  const heading = useRef(null);
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [comparing, setComparing] = useState(false);
  const [stageError, setStageError] = useState("");
  const [jobError, setJobError] = useState("");
  const stageKey = params.get("stage") || parseHash().params.get("stage");
  const stage = work && catalog && (catalog.workflow.find((item) => item.key === stageKey)
    || catalog.workflow.find((item) => item.key === (work.next_stage || "validation")));
  const pageValue = Number(params.get("page"));
  const offsetValue = Number(params.get("offset"));
  const page = Number.isSafeInteger(pageValue) && pageValue > 0 && ["parse", "chunking"].includes(stage?.key) ? pageValue : null;
  const offset = Number.isSafeInteger(offsetValue) && offsetValue > 0 && stage?.key !== "parse"
    ? Math.floor(offsetValue / WORK_PAGE_SIZE) * WORK_PAGE_SIZE : 0;
  const current = useWorkResult(work, stage, page, offset);
  const { detail } = current;
  const job = work?.job;
  const active = workJobActive(job);
  const currentJob = job?.stage === stage?.key ? job : null;
  const blocked = active || submitting || comparing;
  const hasResult = detail?.result || detail?.baseline;
  const visual = hasResult && (["parse", "chunking", "embed"].includes(stage.key) || WORK_EVIDENCE_STAGES.has(stage.key));
  const missing = detail?.inputs.filter((input) => input.summary === null).map((input) => STAGE_SETTING_LABELS[input.stage]) ?? [];

  useEffect(() => {
    const update = ({ detail: saved }) => {
      setSettings((old) => [saved, ...old]);
    };
    document.addEventListener("stage-setting-saved", update);
    return () => document.removeEventListener("stage-setting-saved", update);
  }, [setSettings]);

  useEffect(() => {
    setStageError("");
  }, [stage?.key]);

  useLayoutEffect(() => {
    if (!stage || !compactLayout.matches) return;
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start" });
  }, [stage?.key]);

  useEffect(() => {
    if (submitting && compactLayout.matches) document.getElementById("work-job")?.scrollIntoView({ block: "center" });
  }, [submitting]);

  async function run(config, revision) {
    const invalidates = detail.invalidates ?? [];
    if (invalidates.length && !await confirmDialog("단계 다시 실행",
      `이 설정으로 실행하면 다음 결과를 다시 계산해야 합니다. ${invalidates.map((key) => STAGE_SETTING_LABELS[key]).join(", ")}`,
      "다시 실행")) return;
    setSubmitting(true);
    setStageError("");
    setJobError("");
    try {
      const next = await apiRequest(`${workPath(workId, stage.key)}/start`, {
        method: "POST", body: { config, revision }, keepalive: true,
        sendOpenAI: ["embed", "query_embedding", "generation"].includes(stage.key),
      });
      setWork((prior) => ({ ...prior, job: next }));
    } catch (failure) {
      if (failure.status === 409) {
        const latest = await apiRequest(workPath(workId)).catch(() => null);
        if (latest) setWork(latest);
      }
      setStageError(failure.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function cancel() {
    if (cancelling) return;
    setCancelling(true);
    setJobError("");
    try {
      const next = await apiRequest(`${workPath(workId)}/jobs/${encodeURIComponent(job.job_id)}/cancel`,
        { method: "POST", keepalive: true });
      if (next.status === "done") setWork(await apiRequest(workPath(workId)));
      else setWork((prior) => prior.job?.job_id === job.job_id ? { ...prior, job: next } : prior);
    } catch (failure) {
      setJobError(failure.message);
    } finally {
      setCancelling(false);
    }
  }

  async function compare() {
    setComparing(true);
    setStageError("");
    try {
      const next = await apiRequest(`${workPath(workId)}/comparison`, { method: "POST", body: { revision: detail.revision } });
      const route = parseHash();
      if (route.view === "rag-work" && route.params.get("work") === workId) {
        navigate("rag-work", { work: next.work_id, stage: stage.key });
      }
    } catch (failure) {
      setStageError(failure.message);
    } finally {
      setComparing(false);
    }
  }

  return (
    <>
      <header className="page-head">
        <h1 id="work-title" tabIndex={-1}>{work?.name || "단계별 RAG 작업"}</h1>
        <div className="actions">
          {work && <McpConnections work={work} />}
          <a id="work-back" className="btn" href="#rag-work">내 작업 목록</a>
        </div>
      </header>
      <Status id="work-status" error={error} />
      <article id="work-detail" className="form-stack" hidden={Boolean(error)}>
        {work && <div className="work-question">
          <p id="work-document" className="small faint">
            <PdfLink file={work.source_file} page={1} text={work.source_file} />
            {work.comparison && ` · A 기준: ${work.comparison.name}`}
          </p>
          <p id="work-current-question">{work.question}</p>
        </div>}
        <nav aria-label="작업 단계">
          <ol id="work-steps" className="work-steps">
            {catalog?.workflow.map((item) => (
              <li key={item.key}>
                <a href={workHref(workId, item.key)} aria-current={item.key === stage?.key ? "step" : undefined}>
                  <span>{item.label}</span>
                  <small>{work?.completed.includes(item.key) ? "완료" : work?.ready.includes(item.key) ? "실행 가능" : "대기"}</small>
                </a>
              </li>
            ))}
          </ol>
        </nav>
        {active && !currentJob && <WorkJobStatus {...{ job, cancelling, cancel }} error={jobError} />}
        <div className={`work-columns${visual ? " work-visual-results" : ""}`}>
          <section className="block" hidden={!stage}>
            <div><h2 id="work-stage-title" ref={heading} tabIndex={-1}>{stage?.label}</h2><p id="work-stage-note" className="note">{stage?.help}</p></div>
            <Status id="work-settings-status" error={operatorError || settingsError} />
            {detail && operatorsReady && <StageForm key={`${stage.key}:${detail.revision}`} {...{ work, stage, catalog, detail, settings,
              blocked, run, error: stageError, setError: setStageError }} />}
            <div id="work-inputs">
              {detail?.inputs.length > 0 && <div className="actions work-input-links">
                <span className="small">받는 결과</span>
                {detail.inputs.map((input) => <a key={input.stage} href={workHref(workId, input.stage)}
                  className="small">{STAGE_SETTING_LABELS[input.stage]}</a>)}
              </div>}
              {missing.length > 0 && <p className="note">{missing.join(", ")} 단계부터 실행하세요.</p>}
            </div>
          </section>
          <ResultPane {...{ work, stage, catalog, current, compare, blocked }} requestedOffset={offset} loadingWork={!work || !catalog}
            jobStatus={{ job: currentJob, submitting, cancelling, cancel, error: currentJob ? jobError : "" }} />
        </div>
      </article>
    </>
  );
}

export function Workbench({ params, hidden, enabled }) {
  const [catalog, setCatalog] = useState(null);
  const [error, setError] = useState("");
  const workId = params.get("work");
  useEffect(() => {
    if (!enabled || hidden || catalog) return;
    const controller = new AbortController();
    apiRequest("/rag-work/catalog", { signal: controller.signal }).then(setCatalog).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [catalog, enabled, hidden]);

  return (
    <section id="view-rag-work" className="view-section" hidden={hidden}>
      {enabled && !hidden && (error ? <Status id="work-status" error={error} /> : workId
        ? <WorkDetail key={workId} workId={workId} catalog={catalog} params={params} />
        : <WorkList catalog={catalog} />)}
    </section>
  );
}
