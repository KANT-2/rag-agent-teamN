import { RemoteResultTools } from "../../components/remote-sync/RemoteSync.jsx";
import { RenameButton } from "../../components/RenameButton.jsx";
import { FriendlyError } from "../../components/FriendlyError.jsx";
import { DefaultRunButton, DefaultRunProgress, useDefaultRun } from "./DefaultRun.jsx";
import { OptionExamples, supportsExample } from "../../components/OptionExamples.jsx";
import { StageViews } from "./StageViews.jsx";
import { WorkMap } from "./WorkMap.jsx";
import { glossary, plain } from "../../lib/glossary.js";
import { Field, Select, TextArea, TextInput } from "../../components/form.jsx";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { creatorLabel, workLabel } from "../../lib/format.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { api } from "../../lib/api.js";
import { useAction, useAsync, useCompactLayout } from "../../lib/hooks.js";
import { isJobActive } from "../../lib/jobs.js";
import { STAGE_SETTING_LABELS } from "../../lib/labels.js";
import { operators } from "../../lib/resources.js";
import { navigate, readRoute } from "../../lib/router.js";
import { useConfirm, useToast } from "../../components/feedback.jsx";
import { Button, LoadState, ScreenTitle, Status } from "../../components/ui.jsx";
import { StageForm } from "./StageForm.jsx";
import { EmbeddingAnalysis, WorkExecutionInfo, WorkResultPanel } from "./WorkResults.jsx";
import { RUN_STAGES, workHref, workJobText, workPageImage, workPath, WORK_PAGE_SIZE } from "./work-api.js";
import { useWork, useWorkResult } from "./work-hooks.js";
import { SharedIndexDialog } from "../SharedIndexDialog.jsx";

const stageNames = (keys) => keys.map((key) => STAGE_SETTING_LABELS[key]).join(", ");

function WorkJobStatus({ job, submitting, cancelling, cancel, error, sectionRef, canEdit = true }) {
  const busy = submitting || isJobActive(job);
  const message = submitting ? "실행을 요청하는 중" : job ? workJobText(job) : "";
  const invalidated = job?.invalidated?.length ? `  다시 실행할 단계 ${stageNames(job.invalidated)}` : "";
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
      <Field label="문서" inline><Select value={pdf.filename} onChange={(event) => move(null, 0, event.target.value)}>
          {documents.map((filename) => <option key={filename} value={filename}>{filename}</option>)}
        </Select>
      </Field>
      <button id="work-pdf-prev" className="btn btn-sm" type="button" disabled={pdf.page <= 1}
        onClick={() => move(pdf.page - 1)}>이전 쪽</button>
      <Field label="현재 쪽" inline><TextInput controlWidth="4.5rem" id="work-pdf-page" key={`${pdf.filename}:${pdf.page}`} name="page" type="number" min={1} max={pdf.page_count}
        defaultValue={pdf.page} step={1} required /></Field>
      <span id="work-pdf-total" className="small faint">/ {pdf.page_count}쪽</span>
      <button className="btn btn-sm" type="submit">이동</button>
      <button id="work-pdf-next" className="btn btn-sm" type="button" disabled={pdf.page >= pdf.page_count}
        onClick={() => move(pdf.page + 1)}>다음 쪽</button>
    </form>
  );
}

function ResultPane({ work, stage, current, loadingWork, jobStatus, blocked, draft, preview, question, onTestQuestionChange }) {
  const [sharing, setSharing] = useState(false);
  const [view, setView] = useState('result');
  const { detail, offset, error, loading, retry } = current;
  const saved = useAsync(signal => api(`${workPath(work.work_id, stage.key)}/last-answer`, {signal,query:{limit:WORK_PAGE_SIZE}}),
    [work.work_id, stage.key, work.revision], {enabled: !RUN_STAGES.has(stage.key) && work.completed.includes(stage.key)});
  const result = RUN_STAGES.has(stage.key) ? detail?.result : work.completed.includes(stage.key) ? saved.data?.result : null;
  const loadRows = useCallback(async (record, from, signal) => {
    if (!RUN_STAGES.has(stage.key)) {
      return (await api(`${workPath(work.work_id, stage.key)}/last-answer`, {signal,query:{offset:from,limit:32}})).result;
    }
    const page = await api(workPath(work.work_id, stage.key), {signal,query:{preview:true,offset:from,limit:32,pdf_page:record.pdf?.page,filename:record.pdf?.filename}});
    return [page.result,page.baseline].find(candidate => candidate?.attempt_id === record.attempt_id);
  }, [work.work_id,stage.key]);
  const baseline = detail?.baseline;
  const matches = detail?.matches_baseline;
  const pdf = result?.pdf || baseline?.pdf;
  const loadingResult = (loadingWork || loading || saved.loading) && !jobStatus.submitting && !isJobActive(jobStatus.job);
  useEffect(() => {
    if (preview?.busy || preview?.result || preview?.error) setView('test');
  }, [preview?.busy, preview?.result, preview?.error]);
  const items = [{key:'result',label:stage.key === 'generation' ? '답변' : '실행 결과'},
    ...(!RUN_STAGES.has(stage.key) && work.can_edit !== false ? [{key:'test',label:'테스트'}] : []),
    ...(supportsExample({stage:stage.key,current:detail?.config,changed:draft?.config || detail?.config}) ? [{key:'example',label:'설정 비교'}] : []),
    ...(stage.key === 'embed' && result ? [{key:'analysis',label:'벡터 분석'}] : []),
    {key:'info',label:'실행 정보'}];
  const activeView = items.some(item => item.key === view) ? view : 'result';
  const go = (page, start = 0, filename = pdf?.filename) => {
    const target = workHref(work.work_id, stage.key, { page, offset: start, filename });
    if (target === location.pathname + location.search) { if (error) retry(); }
    else navigate(target);
  };
  const source = { filename: pdf?.filename,
    image: (page, filename = pdf?.filename) => workPageImage(work.work_id, page, filename), goTo: go };
  return <section id="work-result-pane" className="block" aria-labelledby="work-result-title">
    <div className="work-pane-head"><h2 id="work-result-title" tabIndex={-1}>{stage.key === 'generation' ? '답변' : '결과'}
      {stage.key === 'generation' && result && !isJobActive(jobStatus.job) && <span className="answer-arrived" role="status">답변 완료</span>}</h2></div>
    {(jobStatus.submitting || isJobActive(jobStatus.job) || jobStatus.error || jobStatus.job?.status === 'failed' || jobStatus.job?.status === 'cancelled') && <WorkJobStatus {...jobStatus} />}
    {draft?.changed && result && <p className="work-result-notice" role="status">아래는 이전 설정의 결과입니다. 변경한 설정은 아직 반영되지 않았습니다.</p>}
    <StageViews label="단계 결과 보기" items={items} value={activeView} onChange={setView}>
      {activeView === 'result' && <>
        {detail?.empty_answer && detail.previous_answer && <p className="note">최근 실행에 답변 본문이 없어 마지막 답변을 표시합니다.</p>}
        {pdf && <PdfNavigation pdf={pdf} move={go} documents={work.source_files} />}
        <LoadState loading={loadingResult} error={error || saved.error} retry={error ? retry : saved.reload}>실행 결과를 불러오는 중입니다.</LoadState>
        {!RUN_STAGES.has(stage.key) && result && <p className="small faint">최근 답변을 생성할 때 사용한 결과입니다.</p>}
        <div id="work-result" className={baseline ? 'work-results-pair' : undefined} aria-busy={loading || undefined}>
          {baseline && <WorkResultPanel stage={stage.key} result={baseline} label="A 기준" {...{offset,source,loadRows}} />}
          {detail && <WorkResultPanel stage={stage.key} result={result}
            label={detail.previous_answer ? '이전 답변' : baseline ? 'B 비교' : matches ? '가져온 결과' : ''} {...{offset,source,loadRows}} />}
        </div>
        {!result && !RUN_STAGES.has(stage.key) && !loadingResult && <p className="small faint">테스트를 실행하거나 답변을 생성하면 이 단계의 결과를 확인할 수 있습니다.</p>}
      </>}
      {activeView === 'test' && <>
        <section className="work-test-input" aria-label="단계 테스트">
          <p>왼쪽 설정으로 이 단계까지 실행합니다.</p>
          <Field label="테스트 질문"><TextArea name="test-question" form="work-stage-form" rows={3} maxLength={2000}
            value={question} onChange={event => onTestQuestionChange(event.target.value)} disabled={blocked || preview?.busy} /></Field>
          <div className="actions"><button className="btn btn-primary" type="submit" form="work-stage-form" name="work-action" value="test"
            disabled={blocked || preview?.busy || !work.completed.includes('embed') || !question.trim()}>테스트 실행</button>
            {stage.key === 'validation' && <button className="btn" type="submit" form="work-stage-form" name="work-action" value="answer"
              disabled={blocked || preview?.busy || !work.completed.includes('generation')}>생성된 답의 근거 확인</button>}
          </div>
          {!work.completed.includes('embed') && <p className="note">검색용 변환과 색인을 먼저 완료하세요.</p>}
        </section>
        <LoadState loading={preview?.busy}>테스트를 실행하는 중입니다.</LoadState>
        <Status error={preview?.error} />
        {preview?.result && <WorkResultPanel stage={stage.key} result={preview.result} offset={0} source={source} />}
      </>}
      {activeView === 'example' && detail && <OptionExamples stage={stage.key} current={detail.config} changed={draft?.config || detail.config} workId={work.work_id} question={question} hideQuestion={['parse','chunking','embed'].includes(stage.key)} />}
      {activeView === 'analysis' && result && <EmbeddingAnalysis result={result} />}
      {activeView === 'info' && <>
        {preview?.result && <p className="small faint">마지막 테스트 결과의 실행 정보입니다.</p>}
        <WorkExecutionInfo result={preview?.result || result} />
        <div className="work-result-tools actions">
          {stage.key === 'embed' && result?.attempt_id && <button type="button" className="btn btn-sm" disabled={blocked} onClick={() => setSharing(true)}>공유 인덱스 만들기</button>}
          {result && stage.key !== 'generation' && <a id="work-compare" className="btn btn-sm" href={`/experiments?new=work&work=${encodeURIComponent(work.work_id)}`}>이 결과로 비교 실험</a>}
        </div>
        {work.completed.length > 0 && <RemoteResultTools kind="work" recordId={work.work_id} />}
      </>}
    </StageViews>
    {sharing && result?.attempt_id && <SharedIndexDialog initial={[{kind:'work',record_id:result.attempt_id,
      filename:[...work.source_files].sort().join(', '),alias:'현재 작업의 임베딩'}]} onClose={() => setSharing(false)} />}
  </section>;
}

/** 작업 하나: 단계 목록, 고른 단계의 설정, 실행, 실행 결과 */
export function WorkDetail({ workId, catalog, params, active }) {
  const workState = useWork(workId, active);
  const work = workState.data;
  const canEdit = work?.can_edit !== false;
  const loadError = work ? null : workState.error;
  const { data: operatorCatalog, error: operatorError } = operators.use();
  const heading = useRef(null);
  const jobSection = useRef(null);
  const compact = useCompactLayout();
  const confirm = useConfirm();
  const toast = useToast();
  const [autoRunning, setAutoRunning] = useState(false);
  const defaultRun = useDefaultRun({ work, catalog, onWork: workState.set, onRunning: setAutoRunning });
  const [draftQuestion, setDraftQuestion] = useState(null);
  const [testQuestion, setTestQuestion] = useState("");
  const [formError, setFormError] = useState("");
  const [draftState, setDraftState] = useState(null);
  const [previewState, setPreviewState] = useState(null);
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
  const documentStage = ["parse", "chunking"].includes(stage?.key);
  const requestedFile = params.get("filename");
  const filename = documentStage && work?.source_files.includes(requestedFile) ? requestedFile : null;
  const page = Number.isSafeInteger(pageValue) && pageValue > 0 && documentStage ? pageValue : null;
  const offset = 0;
  const current = useWorkResult(work, stage, { page, offset, filename, showResults });
  const { detail } = current;
  const job = work?.job;
  const jobActive = isJobActive(job);
  const currentJob = job?.stage === stage?.key ? job : null;
  const generation = stage?.key === 'generation';
  const answerJob = useRef(null);
  useEffect(() => {
    if (!active || !generation) return;
    if (isJobActive(currentJob)) answerJob.current = currentJob.job_id;
    if (currentJob?.status === 'done' && currentJob.job_id === answerJob.current && !current.loading && detail?.result) {
      answerJob.current = null;
      const title = document.getElementById('work-result-title');
      title?.focus({ preventScroll: true });
      title?.scrollIntoView({ block: 'start', behavior: 'smooth' });
      toast('답변이 도착했어요.');
    }
  }, [active, generation, currentJob?.job_id, currentJob?.status, current.loading, detail?.result, toast]);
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
    const saved = await api(`${workPath(workId, stage.key)}/config`, { method: "PUT", body: { config, revision } })
      .catch(reloadOnConflict);
    workState.set(saved);
    toast("설정 완료");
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

  const draftIdentity = `${workId}:${stage?.key}:${detail?.revision}`;
  const draft = draftState?.identity === draftIdentity ? draftState : null;
  const preview = previewState?.identity === draftIdentity ? previewState : null;
  const resultPane = work && stage && <ResultPane key={`${workId}:${stage.key}`} {...{work,stage,current,blocked,draft,preview}}
    question={generation ? draftQuestion ?? work.question : testQuestion} onTestQuestionChange={setTestQuestion} loadingWork={!catalog}
    jobStatus={{canEdit,job:currentJob,submitting:running.busy,cancelling:cancelling.busy,cancel,error:currentJob ? jobError : '',sectionRef:jobSection}} />;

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
        <div><div className="work-title-line"><ScreenTitle id="work-title">{work ? workLabel(work.name) : "단계별로 만들기"}</ScreenTitle>
          {work && canEdit && <RenameButton key={workId} label="작업" name={work.name} path={`${workPath(workId)}/name`}
            maxLength={120} onSaved={workState.reload} />}</div>
          {work && !canEdit
            ? <p id="work-shared">{creatorLabel(work)}님의 작업이에요  보기 전용이에요. 설정과 결과를 내 작업으로 가져와 이어 갈 수 있어요.</p>
            : <p>단계별 설정을 바꾸고 입력과 결과를 확인합니다.</p>}</div>
        <div className="actions">
          {work?.completed?.includes('embed') && <a id="work-experiment" className="btn"
            href={`/experiments?new=work&work=${encodeURIComponent(work.work_id)}`}>이 결과로 실험하기</a>}
          {work && !canEdit
            ? <Button id="work-reuse" className="btn btn-primary" disabled={blocked} onClick={compare}>이 설정으로 내 작업 만들기</Button>
            : work && catalog ? <DefaultRunButton run={defaultRun} blocked={blocked} /> : null}
          <a id="work-back" className="btn" href="/rag-work">작업 목록</a>
        </div>
      </header>
      <Status id="work-status" error={loadError || comparing.error} />
      {work && canEdit && <DefaultRunProgress run={defaultRun} work={work} />}
      {params.get("from_trace") && <p className="note">이전 실행의 설정을 복사했어요. 단계별 작업은 마지막 검색 계층을 살펴봐요. 여러 검색 계층을 그대로 다시 실행하려면 실행 기록에서 “이 질문 다시 실행”을 눌러 주세요.</p>}
      <article id="work-detail" className="form-stack" hidden={Boolean(loadError)}>
        <div className="work-stage-navigation">
          <WorkMap work={work} workId={workId} stage={stage?.key} runningStage={jobActive ? job.stage === "generation" ? workflow.filter(item => !["parse","chunking","embed"].includes(item.key))[job.progress?.completed ?? 0]?.key : job.stage : null} />
        </div>
        {jobActive && !currentJob && <WorkJobStatus canEdit={canEdit} job={job} cancelling={cancelling.busy} cancel={cancel} error={jobError} />}
        {stage && <div className="work-stage-heading"><h2>{plain(stage.key)}</h2><p>{glossary(stage.key)?.what}</p></div>}
        <div className="work-columns">
          {generation && resultPane}
          <section id="work-setting-pane" className="block" hidden={!stage}>
            <div className="work-pane-head"><h2 id="work-stage-title" ref={heading} tabIndex={-1}>{generation ? (hasResult ? '다시 질문하기' : '질문과 설정') : '설정'}</h2></div>
            <Status id="work-settings-status" error={operatorError} />
            {!showResults && <LoadState loading={current.loading} error={current.error} retry={current.retry}>
              단계 설정을 불러오는 중이에요.
            </LoadState>}
            {detail && !canEdit && <p id="work-shared-settings" className="note">{stageSettingSummary(stage.key, detail.config, operatorCatalog) || "저장된 단계 설정"}</p>}
            {detail && canEdit && operatorCatalog && <StageForm key={`${stage.key}:${detail.revision}`} {...{ work, stage, catalog, operatorCatalog, detail,
              blocked: blocked || autoRunning || detail.revision !== work.revision, run, goNext, question: draftQuestion ?? work.question,
              onQuestionChange: setDraftQuestion, testQuestion, source,
              error: stageError, setError: setFormError, onDraft:setDraftState, onPreview:setPreviewState }} />}
            <div id="work-inputs" hidden={generation}>
              {detail?.inputs?.length > 0 && <div className="actions work-input-links">
                <span className="small">받는 결과</span>
                {detail.inputs.map((input) => <a key={input.stage} href={workHref(workId, input.stage)}
                  className="small">{STAGE_SETTING_LABELS[input.stage]}</a>)}
              </div>}
              {missing.length > 0 && stage?.key !== "generation" && <p className="note">{missing.join(", ")} 단계부터 실행하세요.</p>}
            </div>
          </section>
          {!generation && resultPane}
        </div>
      </article>
    </>
  );
}
