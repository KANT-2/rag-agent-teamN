import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../../lib/api.js";
import { useAction, useAsync, useCompactLayout } from "../../lib/hooks.js";
import { operators } from "../../lib/resources.js";
import { navigate, parseHash, setRouteParams, useRoute } from "../../lib/router.js";
import { STAGE_SETTING_LABELS, stageSettingSummary } from "../../lib/stage-settings.js";
import { useConfirm, useToast } from "../../components/feedback.jsx";
import { RawData } from "../../components/previews.jsx";
import { SettingPicker, useSaveStageSetting } from "../../components/StageSettings.jsx";
import { LoadState } from "../../components/ui.jsx";
import { McpConnections } from "./McpConnections.jsx";
import { StageEditor } from "./StageEditor.jsx";
import { WorkResultPanel, WORK_EVIDENCE_STAGES } from "./WorkResults.jsx";
import { fetchWorkResult, workHref, workJobActive, workJobText, workPageImage, workPath, WORK_PAGE_SIZE } from "./work-api.js";

const POLL_INTERVAL = 1200;
const RUN_STAGES = new Set(["parse", "chunking", "embed", "generation"]);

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
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function load() {
      try {
        const data = await api("/rag-work", { signal: controller.signal });
        if (controller.signal.aborted) return;
        setState({ data, error: null, loading: false });
        if (data.some(({ job }) => workJobActive(job))) timer = setTimeout(load, POLL_INTERVAL);
      } catch (error) {
        if (!controller.signal.aborted) setState((old) => ({ ...old, error, loading: false }));
      }
    }
    load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [attempt]);
  function retry() {
    setState((old) => ({ ...old, error: null, loading: true }));
    setAttempt((n) => n + 1);
  }
  return { ...state, retry };
}

function WorkList({ catalog }) {
  const { data, error, loading, retry } = useWorkList();
  const [busy, setBusy] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const documents = catalog?.documents || [];
  async function create(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const source_files = fields.getAll("source_files");
    if (!source_files.length) {
      setSubmitError("PDF를 한 개 이상 선택하세요.");
      return;
    }
    setBusy(true);
    setSubmitError("");
    try {
      const work = await api("/rag-work", { method: "POST", body: { source_files, name: fields.get("name") } });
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
      <Status id="work-status" error={submitError} />
      <div id="work-start" className="two-col">
        <section className="block">
          <h2>새 작업</h2>
          <form id="work-create" className="form-stack" onSubmit={create}>
            <fieldset id="work-source" className="form-stack">
              <legend>사용할 PDF</legend>
              {documents.map((name) => <label key={name} className="checkbox-label">
                <input name="source_files" type="checkbox" value={name} defaultChecked /> {name}
              </label>)}
            </fieldset>
            <label className="field">작업 이름
              <input id="work-name" name="name" maxLength={120} placeholder="비우면 PDF 이름을 사용" />
            </label>
            <div className="actions">
              <button id="work-create-submit" className="btn btn-primary" type="submit" disabled={busy || !documents.length}>작업 시작</button>
            </div>
          </form>
        </section>
        <section className="block" aria-label="내 작업">
          <h2>내 작업</h2>
          <LoadState loading={loading && !data?.length} error={error} retry={retry}>
            작업을 불러오는 중입니다.
          </LoadState>
          <ul id="work-list" className="rows">
            {data?.map((work) => (
              <li key={work.work_id}>
                <a href={workHref(work.work_id)} className="work-list-link">
                  <strong>{work.name}</strong>
                  <span className="small faint">{(work.source_files || [work.source_file]).join(", ")} · {work.completed.length}/{catalog?.workflow.length} 단계</span>
                  {work.job && <span className="small">{workJobText(work.job)}{workJobActive(work.job) &&
                    <span className="work-job-dots" aria-hidden="true" />}</span>}
                  {work.comparison && <span className="small faint">A 기준 · {work.comparison.name}</span>}
                </a>
              </li>
            ))}
            {data?.length === 0 && !loading && !error && <li className="faint">아직 시작한 작업이 없습니다.</li>}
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
  const { data: operatorCatalog, error: operatorFailure } = operators.use();
  const active = workJobActive(work?.job);
  useEffect(() => {
    const controller = new AbortController();
    api(workPath(workId), { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setWork(data);
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    api("/stage-settings", { signal: controller.signal }).then((saved) => {
      if (!controller.signal.aborted) setSettings(saved.settings);
    }).catch((failure) => {
      if (!controller.signal.aborted) setSettingsError(failure.message);
    });
    return () => controller.abort();
  }, [workId]);

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    let timer;
    async function poll() {
      try {
        const data = await api(workPath(workId), { signal: controller.signal });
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

  return { work, setWork, settings, setSettings, error, settingsError, operatorError: operatorFailure?.message, operatorCatalog };
}

function useWorkResult(work, stage, page, offset, filename, showResults) {
  const [response, setResponse] = useState(null);
  const [retry, setRetry] = useState(0);
  const identity = stage && JSON.stringify([work.work_id, stage.key]);
  const query = identity && JSON.stringify([identity, work.revision, page, offset, filename, retry]);
  useEffect(() => {
    if (!query) return;
    const controller = new AbortController();
    const requestedRoute = location.hash;
    setResponse((prior) => prior?.identity === identity ? { ...prior, error: "" } : null);
    const request = showResults ? fetchWorkResult(work.work_id, stage.key, offset, page, filename, controller.signal)
      : api(`${workPath(work.work_id, stage.key)}/config`, { signal: controller.signal }).then((detail) => ({ detail }));
    request
      .then((data) => {
        if (controller.signal.aborted) return;
        if (location.hash !== requestedRoute) return;
        const pdf = data.detail.result?.pdf || data.detail.baseline?.pdf;
        setRouteParams({ stage: stage.key, filename, page: page == null ? null : pdf?.page, offset: data.offset || null });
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

function PdfNavigation({ pdf, move, documents }) {
  return (
    <form id="work-pdf-navigation" className="actions work-pdf-navigation" onSubmit={(event) => {
      event.preventDefault();
      move(event.currentTarget.elements.namedItem("page").valueAsNumber);
    }}>
      {documents.length > 1 && <label>문서
        <select value={pdf.filename} onChange={(event) => move(null, 0, event.target.value)}>
          {documents.map((filename) => <option key={filename} value={filename}>{filename}</option>)}
        </select>
      </label>}
      <button id="work-pdf-prev" className="btn btn-sm" type="button" disabled={pdf.page <= 1}
        onClick={() => move(pdf.page - 1)}>이전 쪽</button>
      <label>PDF <input id="work-pdf-page" key={`${pdf.filename}:${pdf.page}`} name="page" type="number" min={1} max={pdf.page_count}
        defaultValue={pdf.page} step={1} required /></label>
      <span id="work-pdf-total" className="small faint">/ {pdf.page_count}쪽</span>
      <button className="btn btn-sm" type="submit">이동</button>
      <button id="work-pdf-next" className="btn btn-sm" type="button" disabled={pdf.page >= pdf.page_count}
        onClick={() => move(pdf.page + 1)}>다음 쪽</button>
    </form>
  );
}

function ResultPane({ work, stage, next, current, requestedOffset, loadingWork, jobStatus, compare, blocked }) {
  const { detail, offset = 0, error = "", loading, retry } = current;
  const { result, baseline, matches_baseline: matches } = detail ?? {};
  const pdf = result?.pdf || baseline?.pdf;
  const documents = work?.source_files || (work ? [work.source_file] : []);
  const total = Math.max(result?.total || 0, baseline?.total || 0);
  const loadingResult = (loadingWork || loading) && !jobStatus.submitting && !workJobActive(jobStatus.job);
  const loadingRows = loadingResult && total > WORK_PAGE_SIZE && requestedOffset !== offset;
  const go = (page, start = 0, filename = pdf?.filename) => {
    const href = workHref(work.work_id, stage.key, { page, offset: start, filename });
    if (href === location.hash) {
      if (error) retry();
    } else location.hash = href;
  };
  const workId = work?.work_id;
  const source = {
    filename: pdf?.filename,
    image: (page, filename = pdf?.filename) => workPageImage(workId, page, filename),
    goTo: go,
  };

  return (
    <section id="work-result-pane" className="block" aria-labelledby="work-result-title">
      <div className="block-head">
        <h2 id="work-result-title">실행 결과</h2>
        <div className="actions">
          <a id="work-next" className="btn btn-primary btn-sm" href={next && workHref(workId, next.key)}
            hidden={!result || !next}>다음</a>
          <button id="work-compare" className="btn btn-primary btn-sm" type="button" disabled={blocked}
            hidden={!(result && !work.comparison && !detail?.previous_answer)} onClick={compare}>이 결과로 비교 작업 만들기</button>
        </div>
      </div>
      <WorkJobStatus {...jobStatus} />
      {detail?.empty_answer && detail.previous_answer &&
        <p className="note">최근 실행에서 답변 본문을 받지 못했습니다. 아래에는 마지막으로 받은 답변을 표시합니다.</p>}
      {pdf?.page_count > 0 && <PdfNavigation pdf={pdf} move={go} documents={documents} />}
      {loadingResult && !loadingRows &&
        <Spinner id="work-result-loading">실행 결과를 불러오는 중입니다.</Spinner>}
      <Status id="work-result-status" error={error} />
      {error && <div className="actions"><button className="btn btn-sm" type="button" onClick={retry}>다시 불러오기</button></div>}
      <div id="work-result" className={baseline ? "work-results-pair" : undefined} aria-busy={loading || undefined}>
        {detail && baseline && <WorkResultPanel stage={stage.key} result={baseline} label="A 기준" {...{ offset, source }} />}
        {detail && <WorkResultPanel stage={stage.key} result={result}
          label={detail.previous_answer ? "이전 답변" : baseline ? "B 비교" : matches ? "A에서 가져온 결과" : ""}
          {...{ offset, source }} />}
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

function LastAnswerResult({ work, stage, source }) {
  const [open, setOpen] = useState(() => work.completed.includes(stage));
  const state = useAsync((signal) => api(`${workPath(work.work_id, stage)}/last-answer`, { signal }),
    [work.work_id, stage, work.revision], { enabled: open });
  return <details className="details-block" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>최근 답변 실행 결과</summary>
    {open && <>
      <LoadState loading={state.loading} error={state.error} retry={state.reload}>실행 결과를 불러오는 중입니다.</LoadState>
      {state.data && (state.data.result
        ? <WorkResultPanel stage={stage} result={state.data.result} offset={0} source={source} />
        : <p className="empty">최근 답변에서 이 단계의 실행 결과가 없습니다.</p>)}
    </>}
  </details>;
}

function StageForm({ work, stage, catalog, operatorCatalog, detail, settings, blocked, run, goNext,
  question, onQuestionChange, testQuestion, onTestQuestionChange, source, error, setError }) {
  const editor = useRef(null);
  const save = useSaveStageSetting();
  const [draft, setDraft] = useState(detail.config);
  const [preferred, setPreferred] = useState("");
  const [version, setVersion] = useState(0);
  const generation = stage.key === "generation";
  const query = stage.key === "query";
  const validation = stage.key === "validation";
  const canRun = RUN_STAGES.has(stage.key);
  const ready = work.ready.includes(stage.key);
  const hasIndex = work.completed.includes("embed");
  const testReady = hasIndex && Boolean(testQuestion.trim());
  const [test, testing] = useAction(async (config, input) => {
    const result = await api(`${workPath(work.work_id, stage.key)}/preview`, {
      method: "POST", body: { config, revision: detail.revision, question: input },
      sendKey: input !== null && !["query", "bm25"].includes(stage.key),
    });
    return { result, config, input };
  });
  const tested = !testing.busy && !testing.error && testing.result?.config === draft
    && (testing.result.input === null || testing.result.input === testQuestion.trim()) ? testing.result.result : null;
  const options = settings.filter((item) => item.stage === stage.key);
  const choices = [{ value: "", name: "이 작업의 설정" }, ...options.map((item) => ({
    value: item.setting_id, name: item.name, summary: stageSettingSummary(stage.key, item.config, operatorCatalog),
  }))];
  const load = (saved) => {
    setPreferred(saved?.setting_id || "");
    setDraft(saved?.config || detail.config);
    setVersion((value) => value + 1);
  };
  useEffect(() => {
    const selectSaved = ({ detail: saved }) => {
      if (saved.stage === stage.key) load(saved);
    };
    document.addEventListener("stage-setting-saved", selectSaved);
    return () => document.removeEventListener("stage-setting-saved", selectSaved);
  }, [stage.key, detail.config]);

  function readConfig() {
    const invalid = editor.current.querySelector('[aria-invalid]');
    if (invalid) {
      setError("입력한 설정 값을 확인하세요.");
      invalid.focus();
      return null;
    }
    const field = editor.current.querySelector(":invalid");
    if (field) {
      field.reportValidity();
      return null;
    }
    return draft;
  }
  return (
    <form id="work-stage-form" className="form-stack" onSubmit={(event) => {
      event.preventDefault();
      if (blocked || testing.busy || (canRun ? !ready : !testReady)) return;
      if (generation && !question.trim()) {
        setError("질문을 입력하세요.");
        event.currentTarget.elements.question.focus();
        return;
      }
      const config = readConfig();
      if (!config) return;
      if (canRun) run(config, detail.revision, generation ? question.trim() : undefined);
      else test(config, testQuestion.trim());
    }}>
      {generation && <label className="field">질문
        <textarea name="question" rows={3} maxLength={2000} value={question} disabled={blocked}
          onChange={(event) => onQuestionChange(event.target.value)} required />
      </label>}
      {!canRun && !query && <label className="field">테스트 질문
        <textarea name="test-question" rows={3} maxLength={2000} value={testQuestion} disabled={blocked || testing.busy}
          onChange={(event) => onTestQuestionChange(event.target.value)} />
      </label>}
      {query && (testQuestion.trim() ? <p className="note">테스트 질문 · {testQuestion}</p>
        : <p className="note"><a href={workHref(work.work_id, "query_embedding")}>질문 임베딩</a>에서 테스트 질문을 입력할 수 있습니다.</p>)}
      {(generation || !canRun) && !hasIndex && <p className="note">실행하려면 문서 임베딩·색인을 먼저 완료하세요.</p>}
      <div className="actions">
        {canRun && <button id="work-run" className="btn btn-primary" type="submit" disabled={blocked || !ready}>
          {generation ? "답변 생성" : detail.result && !detail.matches_baseline ? "이 단계 다시 실행" : "이 단계 실행"}
        </button>}
        {!canRun && <>
          <button className="btn" type="submit" disabled={blocked || testing.busy || !testReady}>테스트 실행</button>
          {validation && <button className="btn" type="button" disabled={blocked || testing.busy} onClick={() => {
            const config = readConfig();
            if (config) test(config, null);
          }}>인용 검증 실행</button>}
          <button id="work-next" className="btn btn-primary" type="button" disabled={blocked || testing.busy} onClick={() => {
            const config = readConfig();
            if (config) goNext(config, detail.revision);
          }}>다음</button>
        </>}
        <button id="work-save" className="btn" type="button" disabled={blocked || testing.busy} onClick={() => {
          const config = readConfig();
          if (config) save({ stage: stage.key, config });
        }}>프리셋으로 저장</button>
      </div>
      <div id="work-presets">{options.length > 0 && <SettingPicker id="work-preset" label="저장한 설정" choices={choices}
        value={preferred} onChange={(id) => load(options.find((setting) => setting.setting_id === id))} />}</div>
      <div id="work-editor" ref={editor}><StageEditor key={version} stage={stage} workflow={catalog}
        catalog={operatorCatalog} value={draft} onChange={setDraft} onError={setError} /></div>
      {!canRun && <RawData summary="입력값 미리보기" data={draft} />}
      {testing.busy && <Spinner>테스트를 실행하는 중입니다.</Spinner>}
      {testing.error && <Status error={testing.error.message} />}
      {tested && <>
        <WorkResultPanel stage={stage.key} result={tested} label="테스트 결과" offset={0} source={source} />
        {tested.total > tested.rows.length && <p className="small faint">전체 {tested.total}개 중 처음 {tested.rows.length}개를 표시합니다.</p>}
      </>}
      <Status id="work-stage-status" error={error} />
    </form>
  );
}

function WorkDetail({ workId, catalog, params }) {
  const { work, setWork, settings, setSettings, error, settingsError, operatorError, operatorCatalog } = useWork(workId);
  const heading = useRef(null);
  const compact = useCompactLayout();
  const confirm = useConfirm();
  const toast = useToast();
  const [applying, setApplying] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [comparing, setComparing] = useState(false);
  const [draftQuestion, setDraftQuestion] = useState(null);
  const [testQuestion, setTestQuestion] = useState("");
  const [stageError, setStageError] = useState("");
  const [jobError, setJobError] = useState("");
  const stageKey = params.get("stage") || parseHash().params.get("stage");
  const workflow = catalog ? [
    ...catalog.workflow.filter((item) => item.key !== "generation"),
    ...catalog.workflow.filter((item) => item.key === "generation"),
  ] : [];
  const defaultStage = work && workflow.find((item) => RUN_STAGES.has(item.key) && !work.completed.includes(item.key));
  const stage = work && catalog && (catalog.workflow.find((item) => item.key === stageKey)
    || defaultStage || catalog.workflow.find((item) => item.key === "generation"));
  const next = stage && workflow[workflow.indexOf(stage) + 1];
  const showResults = !stage || RUN_STAGES.has(stage.key);
  const pageValue = Number(params.get("page"));
  const offsetValue = Number(params.get("offset"));
  const documentStage = ["parse", "chunking"].includes(stage?.key);
  const requestedFile = params.get("filename");
  const filename = documentStage && work?.source_files?.includes(requestedFile) ? requestedFile : null;
  const page = Number.isSafeInteger(pageValue) && pageValue > 0 && documentStage ? pageValue : null;
  const offset = showResults && Number.isSafeInteger(offsetValue) && offsetValue > 0 && stage?.key !== "parse"
    ? Math.floor(offsetValue / WORK_PAGE_SIZE) * WORK_PAGE_SIZE : 0;
  const current = useWorkResult(work, stage, page, offset, filename, showResults);
  const { detail } = current;
  const job = work?.job;
  const active = workJobActive(job);
  const currentJob = job?.stage === stage?.key ? job : null;
  const blocked = active || submitting || comparing || applying;
  const hasResult = detail?.result || detail?.baseline;
  const visual = hasResult && (["parse", "chunking", "embed"].includes(stage.key) || WORK_EVIDENCE_STAGES.has(stage.key));
  const missing = detail?.inputs?.filter((input) => input.summary === null).map((input) => STAGE_SETTING_LABELS[input.stage]) ?? [];
  const source = work && { image: (page, filename) => workPageImage(workId, page, filename) };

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
    if (!stage || !compact) return;
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start" });
  }, [stage?.key, compact]);

  useEffect(() => {
    if (submitting && compact) document.getElementById("work-job")?.scrollIntoView({ block: "center" });
  }, [submitting, compact]);

  async function run(config, revision, question) {
    const invalidates = detail.invalidates ?? [];
    if (stage.key !== "generation" && invalidates.length && !await confirm({ title: "단계 다시 실행",
      message: `이 설정으로 실행하면 다음 결과를 다시 계산해야 합니다. ${invalidates.map((key) => STAGE_SETTING_LABELS[key]).join(", ")}`,
      ok: "다시 실행" })) return;
    setSubmitting(true);
    setStageError("");
    setJobError("");
    try {
      const next = await api(`${workPath(workId, stage.key)}/start`, {
        method: "POST", body: { config, revision, question }, keepalive: true,
        sendKey: stage.key === "embed" || stage.key === "generation",
      });
      if (question !== undefined) setDraftQuestion(question);
      setWork((prior) => ({ ...prior, job: next }));
    } catch (failure) {
      if (failure.status === 409) {
        const latest = await api(workPath(workId)).catch(() => null);
        if (latest) setWork(latest);
      }
      setStageError(failure.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function goNext(config, revision) {
    setApplying(true);
    setStageError("");
    try {
      const saved = await api(`${workPath(workId, stage.key)}/config`, {
        method: "PUT", body: { config, revision },
      });
      setWork(saved);
      toast("설정 완료");
      const route = parseHash();
      if (next && route.view === "rag-work" && route.params.get("work") === workId && route.params.get("stage") === stage.key) {
        navigate("rag-work", { work: workId, stage: next.key });
      }
    } catch (failure) {
      if (failure.status === 409) {
        const latest = await api(workPath(workId)).catch(() => null);
        if (latest) setWork(latest);
      }
      setStageError(failure.message);
    } finally {
      setApplying(false);
    }
  }

  async function cancel() {
    if (cancelling) return;
    setCancelling(true);
    setJobError("");
    try {
      const next = await api(`${workPath(workId)}/jobs/${encodeURIComponent(job.job_id)}/cancel`,
        { method: "POST", keepalive: true });
      if (next.status === "done") setWork(await api(workPath(workId)));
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
      const next = await api(`${workPath(workId)}/comparison`, { method: "POST", body: { revision: detail.revision } });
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
        <nav aria-label="작업 단계">
          <ol id="work-steps" className="work-steps">
            {workflow.map((item) => (
              <li key={item.key}>
                <a href={workHref(workId, item.key)} aria-current={item.key === stage?.key ? "step" : undefined}>
                  <span>{item.label}</span>
                  <small>{!RUN_STAGES.has(item.key) ? work?.configured?.includes(item.key) ? "설정 완료" : "설정 전" :
                    work?.completed.includes(item.key) ? "완료" : work?.ready.includes(item.key) ? "실행 가능" : "대기"}</small>
                </a>
              </li>
            ))}
          </ol>
        </nav>
        {active && !currentJob && <WorkJobStatus {...{ job, cancelling, cancel }} error={jobError} />}
        <div className={showResults ? `work-columns${visual ? " work-visual-results" : ""}` : "form-stack"}>
          <section className="block" hidden={!stage}>
            <div><h2 id="work-stage-title" ref={heading} tabIndex={-1}>{stage?.label}</h2><p id="work-stage-note" className="note">{stage?.help}</p></div>
            <Status id="work-settings-status" error={operatorError || settingsError} />
            {!showResults && <LoadState loading={current.loading} error={current.error} retry={current.retry}>
              단계 설정을 불러오는 중입니다.
            </LoadState>}
            {detail && operatorCatalog && <StageForm key={`${stage.key}:${detail.revision}`} {...{ work, stage, catalog, operatorCatalog, detail, settings,
              blocked: blocked || detail.revision !== work.revision, run, goNext, question: draftQuestion ?? work.question,
              onQuestionChange: setDraftQuestion, testQuestion, onTestQuestionChange: setTestQuestion, source,
              error: stageError, setError: setStageError }} />}
            {!showResults && <LastAnswerResult key={stage.key} work={work} stage={stage.key} source={source} />}
            <div id="work-inputs">
              {detail?.inputs?.length > 0 && <div className="actions work-input-links">
                <span className="small">받는 결과</span>
                {detail.inputs.map((input) => <a key={input.stage} href={workHref(workId, input.stage)}
                  className="small">{STAGE_SETTING_LABELS[input.stage]}</a>)}
              </div>}
              {missing.length > 0 && stage?.key !== "generation" && <p className="note">{missing.join(", ")} 단계부터 실행하세요.</p>}
            </div>
          </section>
          {showResults && <ResultPane {...{ work, stage, next, current, compare, blocked }} requestedOffset={offset} loadingWork={!work || !catalog}
            jobStatus={{ job: currentJob, submitting, cancelling, cancel, error: currentJob ? jobError : "" }} />}
        </div>
      </article>
    </>
  );
}

export function Workbench({ active }) {
  const { params } = useRoute();
  const [catalog, setCatalog] = useState(null);
  const [error, setError] = useState("");
  const [catalogAttempt, setCatalogAttempt] = useState(0);
  const workId = params.get("work");
  useEffect(() => {
    if (!active || catalog) return;
    const controller = new AbortController();
    api("/rag-work/catalog", { signal: controller.signal }).then(setCatalog).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [catalog, active, catalogAttempt]);

  function retryCatalog() {
    setError("");
    setCatalogAttempt((n) => n + 1);
  }

  return (
    <section id="view-rag-work" className="view-section">
      {active && <>
        <LoadState loading={catalogAttempt > 0 && !catalog && !error} error={error} retry={retryCatalog}>
          작업 설정을 불러오는 중입니다.
        </LoadState>
        {workId ? <WorkDetail key={workId} workId={workId} catalog={catalog} params={params} />
          : <WorkList catalog={catalog} />}
      </>}
    </section>
  );
}
