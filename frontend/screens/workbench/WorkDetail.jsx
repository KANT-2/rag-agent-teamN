import { RemoteResultTools } from "../../components/remote-sync/RemoteSync.jsx";
import { FriendlyError } from "../../components/FriendlyError.jsx";
import { DefaultRun } from "./DefaultRun.jsx";
import { StageIntro } from "../../components/Glossary.jsx";
import { WorkMap } from "./WorkMap.jsx";
import { plain } from "../../lib/glossary.js";
import { Field, Select, TextInput } from "../../components/form.jsx";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { creatorLabel, workLabel } from "../../lib/format.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { api } from "../../lib/api.js";
import { useAction, useCompactLayout } from "../../lib/hooks.js";
import { isJobActive } from "../../lib/jobs.js";
import { STAGE_SETTING_LABELS } from "../../lib/labels.js";
import { operators, stageSettings } from "../../lib/resources.js";
import { navigate, readRoute } from "../../lib/router.js";
import { useConfirm, useToast } from "../../components/feedback.jsx";
import { Button, LoadState, ScreenTitle, Status } from "../../components/ui.jsx";
import { McpConnections } from "./McpConnections.jsx";
import { LastAnswerResult, StageForm } from "./StageForm.jsx";
import { WorkResultPanel, WORK_EVIDENCE_STAGES } from "./WorkResults.jsx";
import { RUN_STAGES, workHref, workJobText, workPageImage, workPath, WORK_PAGE_SIZE } from "./work-api.js";
import { useWork, useWorkResult } from "./work-hooks.js";
import { SharedIndexDialog } from "../SharedIndexDialog.jsx";

const stageNames = (keys) => keys.map((key) => STAGE_SETTING_LABELS[key]).join(", ");

function WorkJobStatus({ job, submitting, cancelling, cancel, error, sectionRef, canEdit = true }) {
  const busy = submitting || isJobActive(job);
  const message = submitting ? "실행을 요청하는 중" : job ? workJobText(job) : "";
  const invalidated = job?.invalidated?.length ? ` · 다시 실행할 단계 ${stageNames(job.invalidated)}` : "";
  if (!message && !error) return null;
  return (
    <section id="work-job" ref={sectionRef} className="work-job" aria-label="단계 실행 상태">
      {busy && <span id="work-job-spinner" className="job-spinner" aria-hidden="true" />}
      <p id="work-job-status" role="status">
        <span id="work-job-message" className={`status-text${job?.status === "failed" && !submitting ? " error" : ""}`}>
          {message}{!submitting && invalidated}
        </span>
        {busy && <span className="work-job-dots" aria-hidden="true" />}
      </p>
      {canEdit && isJobActive(job) && <button id="work-job-cancel" type="button" className="btn btn-sm"
        disabled={cancelling || Boolean(job.cancel_requested)} onClick={cancel}>
        {job.cancel_requested ? "취소 중" : "실행 취소"}
      </button>}
      {job?.status === "failed" && <FriendlyError error={job.error} />}
      <Status id="work-job-error" error={error} />
    </section>
  );
}

function PdfNavigation({ pdf, move, documents }) {
  return (
    <form id="work-pdf-navigation" className="actions" onSubmit={(event) => {
      event.preventDefault();
      move(event.currentTarget.elements.namedItem("page").valueAsNumber);
    }}>
      {documents.length > 1 && <Field label="문서" inline><Select value={pdf.filename} onChange={(event) => move(null, 0, event.target.value)}>
          {documents.map((filename) => <option key={filename} value={filename}>{filename}</option>)}
        </Select>
      </Field>}
      <button id="work-pdf-prev" className="btn btn-sm" type="button" disabled={pdf.page <= 1}
        onClick={() => move(pdf.page - 1)}>이전 쪽</button>
      <Field label="PDF" inline><TextInput controlWidth="4.5rem" id="work-pdf-page" key={`${pdf.filename}:${pdf.page}`} name="page" type="number" min={1} max={pdf.page_count}
        defaultValue={pdf.page} step={1} required /></Field>
      <span id="work-pdf-total" className="small faint">/ {pdf.page_count}쪽</span>
      <button className="btn btn-sm" type="submit">이동</button>
      <button id="work-pdf-next" className="btn btn-sm" type="button" disabled={pdf.page >= pdf.page_count}
        onClick={() => move(pdf.page + 1)}>다음 쪽</button>
    </form>
  );
}

function ResultPane({ work, stage, next, current, requestedOffset, loadingWork, jobStatus, compare, blocked }) {
  const [sharing, setSharing] = useState(false);
  const { detail, offset, error, loading, retry } = current;
  const { result, baseline, matches_baseline: matches } = detail ?? {};
  const pdf = result?.pdf || baseline?.pdf;
  const total = Math.max(result?.total || 0, baseline?.total || 0);
  const loadingResult = (loadingWork || loading) && !jobStatus.submitting && !isJobActive(jobStatus.job);
  const loadingRows = loadingResult && total > WORK_PAGE_SIZE && requestedOffset !== offset;
  const workId = work?.work_id;
  const go = (page, start = 0, filename = pdf?.filename) => {
    const target = workHref(workId, stage.key, { page, offset: start, filename });
    if (target === location.pathname + location.search) {
      if (error) retry();
    } else navigate(target);
  };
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
          {stage?.key === "embed" && result?.attempt_id && <button type="button" className="btn btn-sm"
            disabled={blocked} onClick={() => setSharing(true)}>공유 인덱스 만들기</button>}
          <a id="work-next" className="btn btn-primary btn-sm" href={next && workHref(workId, next.key)}
            hidden={!result || !next}>다음</a>
          <button id="work-compare" className="btn btn-primary btn-sm" type="button" disabled={!result}
            hidden={!(result && !detail?.previous_answer)} onClick={()=>navigate(`/experiments?new=work&work=${encodeURIComponent(work.work_id)}`)}>비교 실험 시작하기</button>
        </div>
      </div>
      <WorkJobStatus {...jobStatus} />
      {detail?.empty_answer && detail.previous_answer &&
        <p className="note">최근 실행에서 답변 본문을 받지 못했어요. 아래에는 마지막으로 받은 답변을 보여 줘요.</p>}
      {pdf?.page_count > 0 && <PdfNavigation pdf={pdf} move={go} documents={work?.source_files || []} />}
      <LoadState loading={loadingResult && !loadingRows} className="work-result-loading">실행 결과를 불러오는 중이에요.</LoadState>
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
        <LoadState loading={loadingRows} className="work-result-loading">다음 결과를 불러오는 중이에요.</LoadState>
      </div>}
      {sharing && result?.attempt_id && <SharedIndexDialog initial={[{ kind: "work", record_id: result.attempt_id,
        filename: [...work.source_files].sort().join(", "), alias: "현재 작업의 임베딩" }]}
        onClose={() => setSharing(false)} />}
    </section>
  );
}

/** 작업 하나: 단계 목록, 고른 단계의 설정·실행, 실행 결과 */
export function WorkDetail({ workId, catalog, params, active }) {
  const workState = useWork(workId, active);
  const work = workState.data;
  const canEdit = work?.can_edit !== false;
  const loadError = work ? null : workState.error;
  const { data: operatorCatalog, error: operatorError } = operators.use();
  const { data: settings = [], error: settingsError } = stageSettings.use();
  const heading = useRef(null);
  const jobSection = useRef(null);
  const compact = useCompactLayout();
  const confirm = useConfirm();
  const toast = useToast();
  const [autoRunning, setAutoRunning] = useState(false);
  const [draftQuestion, setDraftQuestion] = useState(null);
  const [testQuestion, setTestQuestion] = useState("");
  const [formError, setFormError] = useState("");
  const workflow = catalog?.workflow || [];
  // 주소에 단계가 없으면 처음 연 때 아직 실행하지 않은 첫 단계를 고르고, 실행이 끝나도 그 단계에 머문다
  const firstOpen = work && catalog
    ? workflow.find((item) => RUN_STAGES.has(item.key) && !work.completed.includes(item.key))?.key ?? "generation" : null;
  const [openedStage, setOpenedStage] = useState(null);
  if (firstOpen && !openedStage) setOpenedStage(firstOpen);
  const stageKey = params.get("stage");
  const stage = work && catalog && (catalog.workflow.find((item) => item.key === stageKey)
    || catalog.workflow.find((item) => item.key === (openedStage ?? firstOpen)));
  const next = stage && workflow[workflow.indexOf(stage) + 1];
  const showResults = !stage || RUN_STAGES.has(stage.key);
  const pageValue = Number(params.get("page"));
  const offsetValue = Number(params.get("offset"));
  const documentStage = ["parse", "chunking"].includes(stage?.key);
  const requestedFile = params.get("filename");
  const filename = documentStage && work?.source_files.includes(requestedFile) ? requestedFile : null;
  const page = Number.isSafeInteger(pageValue) && pageValue > 0 && documentStage ? pageValue : null;
  const offset = showResults && Number.isSafeInteger(offsetValue) && offsetValue > 0 && stage?.key !== "parse"
    ? Math.floor(offsetValue / WORK_PAGE_SIZE) * WORK_PAGE_SIZE : 0;
  const current = useWorkResult(work, stage, { page, offset, filename, showResults });
  const { detail } = current;
  const job = work?.job;
  const jobActive = isJobActive(job);
  const currentJob = job?.stage === stage?.key ? job : null;
  const source = work && { image: (number, file) => workPageImage(workId, number, file) };

  /** 409: 다른 탭에서 작업이 바뀌었으면 최신 작업을 받아 두고 같은 오류를 보여 준다 */
  async function reloadOnConflict(failure) {
    if (failure.status === 409) {
      const latest = await api(workPath(workId)).catch(() => null);
      if (latest) workState.set(latest);
    }
    throw failure;
  }

  const [startRun, running] = useAction(async (config, revision, question, sources) => {
    const started = await api(`${workPath(workId, stage.key)}/start`, {
      method: "POST", body: { config, revision, question, sources }, keepalive: true,
      sendKey: !sources && (stage.key === "embed" || stage.key === "generation"),
    }).catch(reloadOnConflict);
    if (question !== undefined) setDraftQuestion(question);
    workState.set((prior) => ({ ...prior, job: started }));
  });

  const [applyConfig, applying] = useAction(async (config, revision) => {
    const from = readRoute().params.get("stage");
    const saved = await api(`${workPath(workId, stage.key)}/config`, { method: "PUT", body: { config, revision } })
      .catch(reloadOnConflict);
    workState.set(saved);
    toast("설정 완료");
    // 저장하는 동안 다른 단계나 화면으로 옮기지 않았을 때만 다음 단계로 간다
    const route = readRoute();
    if (next && route.view === "rag-work" && route.params.get("work") === workId && route.params.get("stage") === from) {
      navigate(workHref(workId, next.key));
    }
  });

  const [cancel, cancelling] = useAction(async () => {
    const cancelled = await api(`${workPath(workId)}/jobs/${encodeURIComponent(job.job_id)}/cancel`,
      { method: "POST", keepalive: true });
    if (cancelled.status === "done") workState.set(await api(workPath(workId)));
    else workState.set((prior) => (prior.job?.job_id === job.job_id ? { ...prior, job: cancelled } : prior));
  });

  const [createComparison, comparing] = useAction(async () => {
    const created = await api(`${workPath(workId)}/reuse`, { method: "POST", body: { revision: work.revision } });
    const route = readRoute();
    if (route.view === "rag-work" && route.params.get("work") === workId) {
      navigate(workHref(created.work_id, stage.key));
    }
  });

  const actionError = running.error || applying.error || comparing.error;
  const stageError = formError || actionError?.message || "";
  const jobError = cancelling.error?.message || "";
  const blocked = jobActive || running.busy || comparing.busy || applying.busy;
  const hasResult = detail?.result || detail?.baseline;
  const visual = hasResult && (["parse", "chunking", "embed"].includes(stage.key) || WORK_EVIDENCE_STAGES.has(stage.key));
  const missing = detail?.inputs?.filter((input) => input.summary === null).map((input) => STAGE_SETTING_LABELS[input.stage]) ?? [];

  function clearStageErrors() {
    setFormError("");
    running.reset();
    applying.reset();
    comparing.reset();
  }

  async function run(config, revision, question, sources) {
    const offline = ["parse", "chunking", "embed"];
    const replaced = offline.slice(0, offline.indexOf(stage.key) + 1);
    const invalidates = sources ? work.completed.filter((key) => !replaced.includes(key)) : detail.invalidates ?? [];
    if (stage.key !== "generation" && invalidates.length && !await confirm({ title: "단계 다시 실행",
      message: `이 설정으로 실행하면 다음 결과를 다시 계산해야 해요. ${stageNames(invalidates)}`,
      ok: "다시 실행" })) return;
    clearStageErrors();
    cancelling.reset();
    startRun(config, revision, question, sources);
  }

  function goNext(config, revision) {
    clearStageErrors();
    applyConfig(config, revision);
  }

  function compare() {
    clearStageErrors();
    createComparison();
  }

  useEffect(() => {
    clearStageErrors();
  }, [stage?.key]);

  useLayoutEffect(() => {
    if (!stage || !compact) return;
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start" });
  }, [stage?.key, compact]);

  useEffect(() => {
    if (running.busy && compact) jobSection.current?.scrollIntoView({ block: "center" });
  }, [running.busy, compact]);

  return (
    <>

      <header className="page-head">
        <div><ScreenTitle id="work-title">{work ? workLabel(work.name) : "단계별로 만들기"}</ScreenTitle>
          {work && !canEdit
            ? <p id="work-shared">{creatorLabel(work)}님의 작업이에요 · 보기 전용이에요. 설정과 결과를 내 작업으로 가져와 이어 갈 수 있어요.</p>
            : <p>지금 역의 결과를 보고 다음 역으로 가요. 처음이면 기본 설정으로 끝까지 실행해 보세요.</p>}</div>
        <div className="actions">
          {work && !canEdit
            ? <Button id="work-reuse" className="btn btn-primary" disabled={blocked} onClick={compare}>이 설정으로 내 작업 만들기</Button>
            : <Button className="btn btn-primary" disabled={!stage} onClick={()=>heading.current?.scrollIntoView({block:"start"})}>지금 역 살펴보기</Button>}
          <a id="work-back" className="btn" href="/rag-work">작업 목록</a>
        </div>
      </header>
      <Status id="work-status" error={loadError || comparing.error} />
      {work && (canEdit || work.completed?.length > 0) && <div className="work-tools">
        {canEdit && <details className="details-block"><summary>다른 도구와 연결</summary><p className="note">다른 도구에서 이 작업의 설정과 결과를 읽을 수 있게 연결해요.</p><McpConnections work={work} /></details>}
        {work.completed?.length > 0 && !isJobActive(work.job) && <RemoteResultTools kind="work" recordId={work.work_id}/>}
      </div>}
      {params.get("from_trace") && <p className="note">이전 실행의 설정을 복사했어요. 단계별 작업은 마지막 검색 계층을 살펴봐요. 여러 검색 계층을 그대로 다시 실행하려면 실행 기록에서 “이 질문 다시 실행”을 눌러 주세요.</p>}
      <article id="work-detail" className="form-stack" hidden={Boolean(loadError)}>
        {work && canEdit && catalog && <DefaultRun work={work} catalog={catalog} onWork={workState.set} blocked={blocked} onRunning={setAutoRunning} />}
        <WorkMap work={work} workId={workId} stage={stage?.key} runningStage={jobActive ? job.stage === "generation" ? workflow.filter(item => !["parse","chunking","embed"].includes(item.key))[job.progress?.completed ?? 0]?.key : job.stage : null} />
        {jobActive && !currentJob && <WorkJobStatus canEdit={canEdit} job={job} cancelling={cancelling.busy} cancel={cancel} error={jobError} />}
        <div className={showResults ? `work-columns${visual ? " work-visual-results" : ""}` : "form-stack"}>
          <section className="block" hidden={!stage}>
            <div><h2 id="work-stage-title" ref={heading} tabIndex={-1}>{stage && plain(stage.key)}</h2>{stage && <StageIntro name={stage.key} />}</div>
            <Status id="work-settings-status" error={operatorError || settingsError} />
            {!showResults && <LoadState loading={current.loading} error={current.error} retry={current.retry}>
              단계 설정을 불러오는 중이에요.
            </LoadState>}
            {detail && !canEdit && <p id="work-shared-settings" className="note">{stageSettingSummary(stage.key, detail.config, operatorCatalog) || "저장된 단계 설정"}</p>}
            {detail && canEdit && operatorCatalog && <StageForm key={`${stage.key}:${detail.revision}`} {...{ work, stage, catalog, operatorCatalog, detail, settings,
              blocked: blocked || autoRunning || detail.revision !== work.revision, run, goNext, question: draftQuestion ?? work.question,
              onQuestionChange: setDraftQuestion, testQuestion, onTestQuestionChange: setTestQuestion, source,
              error: stageError, setError: setFormError }} />}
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
            jobStatus={{ canEdit, job: currentJob, submitting: running.busy, cancelling: cancelling.busy, cancel, error: currentJob ? jobError : "",
              sectionRef: jobSection }} />}
        </div>
      </article>
    </>
  );
}
