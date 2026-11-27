import { SettledContent } from "../components/SettledContent.jsx";
import { href, setRouteParams, useScreenParams } from "../lib/router.js";
import { creatorLabel } from "../lib/format.js";
import { Field, FieldNote, FieldSet, OptionCard, OptionList, Select, TextArea, TextInput } from "../components/form.jsx";
import { useEffect, useRef, useState } from "react";
import { useConfirm, useToast } from "../components/feedback.jsx";
import { PipelineView } from "../components/ResultData.jsx";
import { Button, KvList, LoadState, ScreenTitle, Status, Tag } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { fmtTime } from "../lib/format.js";
import { useAction, useAsync } from "../lib/hooks.js";
import { useJobs } from "../lib/jobs.js";
import { fmtMetric, recordHref, shortSha } from "../lib/records.js";

const PATH = "/submissions";

function OfficialRules({ rules }) {
  if (!rules) return null;
  return <section className="block" aria-label="공식 채점 조건">
    <h2>공식 채점 조건</h2>
    <FieldNote>공식 기준 안내예요. 기록의 추가 문서를 제한하지 않으며, 기준과의 차이는 경고로 보여 줘요.</FieldNote>
    <KvList rows={[
      ["답변 모델", rules.generation_model],
      ["임베딩 모델", rules.embedding_model],
      ["임베딩 차원", rules.embedding_dimensions?.toLocaleString("ko")],
    ]} />
    {rules.documents?.length > 0 && <ul className="rows submission-official-docs" aria-label="공식 PDF">
      {rules.documents.map((doc) => <li key={doc.document_id}>
        <span>{doc.file_name}</span><span className="small faint">{doc.pages}쪽</span>
      </li>)}
    </ul>}
  </section>;
}

function GradingKey({ state, onSaved }) {
  const toast = useToast();
  const [save, action] = useAction(async (form) => {
    const key = new FormData(form).get("key").trim();
    if (!key) throw new Error("채점용 OpenAI API 키를 입력하세요.");
    const result = await api(`${PATH}/grading-key`, { method: "PUT", body: { key } });
    form.reset();
    onSaved();
    if (result.configured) toast("채점용 API 키를 저장했어요.");
  });

  return <section id="submission-grading-key" tabIndex={-1} className="block" aria-label="채점용 OpenAI 키">
    <div className="block-head"><h2>채점용 OpenAI 키</h2>
      {state.data && <Tag className={state.data?.configured ? "tag-ok" : "tag-warn"}>
        {state.data?.configured ? "키 저장됨" : "키 필요"}
      </Tag>}
    </div>
    <LoadState loading={state.loading} error={state.error} retry={state.reload}>채점용 키 상태를 확인하는 중이에요.</LoadState>
    <form className="inline-form submission-key-form" onSubmit={(event) => {
      event.preventDefault();
      save(event.currentTarget);
    }}>
      <Field label="채점용 OpenAI API 키"><TextInput name="key" type="password" autoComplete="new-password" spellCheck={false} maxLength={512}
          required disabled={!state.data || action.busy} />
      </Field>
      <Button type="submit" busy={action.busy}>{state.data?.configured ? "키 변경" : "키 저장"}</Button>
    </form>
    <Status error={action.error} />
  </section>;
}

function RecordSummary({ candidate }) {
  return <section className="block" aria-label="고정 기록">
    <div className="block-head"><h2>고정 기록</h2><a className="small" href={recordHref(candidate.record_id)}>기록 보기</a></div>
    <KvList rows={[["기록", candidate.title], ["실행한 코드", `${shortSha(candidate.commit_sha)}${candidate.dirty ? " + code.diff" : ""}`],
      ["배포된 코드", shortSha(candidate.deployed_commit)], ["설정 해시", candidate.config_hash]]} />
    {candidate.config && <details className="technical-details"><summary>실행 설정과 프롬프트</summary><PipelineView config={candidate.config}/></details>}
  </section>;
}

function IndexOptions({ indexes, selected, onSelect, disabled }) {
  return <FieldSet disabled={disabled} legend="제출에 사용할 색인">
    <OptionList>
      {indexes.map((index) => <OptionCard key={index.index_version} name="submission-index" value={index.index_version}
        checked={selected === index.index_version} onChange={() => onSelect(index.index_version)} code="기록이 평가한 색인"
        summary={<>
          <span>{[index.index_version, index.documents?.length && `문서 ${index.documents.length}개`,
            index.chunk_count != null && `청크 ${index.chunk_count.toLocaleString("ko")}개`,
            index.embedding_dim != null && `${index.embedding_dim.toLocaleString("ko")}차원`].filter(Boolean).join("  ")}</span>
          {index.documents?.length > 0 && <span>{index.documents.join(", ")}</span>}
        </>} />)}
    </OptionList>
  </FieldSet>;
}

function IndexPreparation({ candidate, onQueued }) {
  const [prepare, preparing] = useAction(async () => {
    await api(`${PATH}/index`, { method: "POST", body: { record_id: candidate.record_id } });
    onQueued();
  });
  const job = candidate.index_job;
  const running = job && ["queued", "running"].includes(job.status);
  return <div className="form-stack">
    <p className="note">공유 청크와 벡터를 서버의 벡터 DB 캐시에 복원합니다. 제출에 사용한 캐시는 평가가 끝난 뒤에도 유지됩니다.</p>
    {job && <p className="small">{running ? `색인 준비 중 ${job.progress?.message || ""}` : job.status === "failed" ? `지난 준비 실패: ${job.error || ""}` : null}
      {job.job_id && <> <a href={href("jobs", { job: job.job_id })}>작업 보기</a></>}</p>}
    {candidate.can_build_index && <Button busy={preparing.busy} onClick={prepare}>색인 준비</Button>}
    <Status error={preparing.error} />
  </div>;
}

function Candidate({ recordId, keyConfigured, keyRevision, onChanged }) {
  const confirm = useConfirm();
  const toast = useToast();
  const { finished } = useJobs();
  const submitTrigger = useRef(null), restoreSubmitFocus = useRef(false);
  const [index, selectIndex] = useState("");
  const details = useAsync((signal) => api(`${PATH}/candidates/${encodeURIComponent(recordId)}`, { signal }), [recordId, keyRevision, finished]);
  const candidate = details.data;

  const refreshOnConflict = (error) => {
    if (error.status === 409) {
      toast(error.message, true);
      onChanged();
    }
    throw error;
  };
  const indexes = candidate?.indexes || [];
  const indexVersion = indexes.find((item) => item.index_version === index)?.index_version || indexes[0]?.index_version;
  const selected = indexes.find((item) => item.index_version === indexVersion);
  const warnings = [...(candidate?.warnings || []), ...(selected?.warnings || [])];
  const [submit, submitting] = useAction(async () => {
    if (!await confirm({ title: "제출 잠금 확인", ok: "제출 확정",
      message: `‘${candidate.title}’ 기록의 설정, 그 기록이 평가한 색인과 현재 배포 버전을 평가 종료까지 고정해요. Portal 제출은 화면에 표시되는 값으로 직접 진행해 주세요.` })) {
      restoreSubmitFocus.current = true;
      return;
    }
    await api(`${PATH}/activate`, { method: "POST",
      body: { record_id: recordId, index_version: indexVersion } }).catch(refreshOnConflict);
    onChanged();
  });
  useEffect(()=>{
    if(submitting.busy||!restoreSubmitFocus.current)return;
    restoreSubmitFocus.current=false;
    const frame=requestAnimationFrame(()=>{if(document.activeElement===document.body)submitTrigger.current?.focus({preventScroll:true});});
    return()=>cancelAnimationFrame(frame);
  },[submitting.busy]);
  const blocked = details.loading || Boolean(details.error) || submitting.busy;

  return <div className="form-stack">
    <LoadState loading={details.loading && !candidate} error={details.error} retry={details.reload}>고른 기록의 제출 준비 상태를 확인하는 중이에요.</LoadState>
    {candidate && <div className="submission-columns">
      <section className="block" aria-label="제출 준비 상태">
        <div className="block-head"><h2>제출 준비</h2>
          <Tag className={candidate.eligible && keyConfigured ? "tag-ok" : "tag-warn"}>
            {candidate.eligible && keyConfigured ? "제출 가능" : "준비 필요"}
          </Tag>
        </div>
        {candidate.issues?.length > 0 && <ul className="submission-issues">
          {candidate.issues.map(({ code, message }) => <li key={`${code}-${message}`}>{message}</li>)}
        </ul>}
        {warnings.length > 0 && <section aria-label="제출 호환성 경고" className="note">
          <strong>확인 사항  제출을 막지 않아요</strong>
          <ul>{warnings.map(({ code, message }) => <li key={code}>{message}</li>)}</ul>
        </section>}
        {indexes.length > 0 ? <IndexOptions indexes={indexes} selected={indexVersion} onSelect={selectIndex} disabled={blocked} />
          : <IndexPreparation candidate={candidate} onQueued={details.reload} />}
        <Status error={submitting.error} />
        <div className="actions">
          <Button ref={submitTrigger} className="btn btn-primary" aria-haspopup="dialog" busy={submitting.busy}
            disabled={blocked || !candidate.eligible || !indexVersion || !keyConfigured} onClick={submit}>제출</Button>
          {!keyConfigured && <a className="btn" href="#submission-grading-key">채점용 키 연결</a>}
          {(!candidate.eligible || !indexVersion || !keyConfigured) && <p className="note">{!keyConfigured?'채점용 키를 먼저 저장해 주세요.':!indexVersion?'색인을 먼저 준비해 주세요.':'위의 준비 필요 항목을 먼저 해결해 주세요.'}</p>}
        </div>
      </section>
      <RecordSummary candidate={candidate} />
    </div>}
  </div>;
}

function CopyField({ label, value, onCopy, multiline = false }) {
  const select = (event) => event.currentTarget.select();
  return <Field label={label} className="submission-copy-field">
    <div className="submission-copy-control" data-multiline={multiline || undefined}>
      {multiline ? <TextArea readOnly rows={4} value={value} onFocus={select} />
        : <TextInput monospace readOnly value={value} onFocus={select} />}
      <Button className="btn btn-sm" aria-label={`${label} 복사`} disabled={!value} onClick={() => onCopy(value)}>복사</Button>
    </div>
  </Field>;
}

function RunnerBearer({ locked, state, onIssued, onCopied }) {
  const confirm = useConfirm();
  const toast = useToast();
  const path = `${PATH}/runner-bearer`;
  const [token, setToken] = useState("");
  const [change, changing] = useAction(async (enable) => {
    if (state.data?.configured && !await confirm(enable
      ? { title: "Runner 토큰 재발급", message: "기존 토큰은 즉시 만료돼요. Portal에 새 토큰을 등록하세요.", ok: "재발급" }
      : { title: "Runner 인증 해제", message: "Runner API가 토큰 없이 요청을 받도록 바뀌어요. Portal에서도 인증 없음을 선택하세요.", ok: "인증 해제" })) return;

    if (enable) {
      const result = await api(path, { method: "POST" });
      setToken(result.token);
      onIssued();
    } else {
      await api(path, { method: "DELETE", as: "none" });
      setToken("");
    }
    state.reload();
  });
  const [copy, copying] = useAction(async (value) => {
    await navigator.clipboard.writeText(value);
    toast("Runner 토큰을 복사했어요.");
    onCopied();
  });

  return <section className="block" aria-label="Runner 인증">
    <div className="block-head">
      <h2>평가 연결  인증 토큰</h2>
      {state.data && <Tag className={state.data?.configured ? "tag-ok" : ""}>
        {state.data?.configured ? "Bearer" : "인증 없음"}
      </Tag>}
    </div>
    <LoadState loading={state.loading} error={state.error} retry={state.reload}>Runner 인증 상태를 확인하는 중이에요.</LoadState>
    <>
      <p className="note">Portal이 이 실험실에 질문을 보낼 때 쓸 비밀 출입증을 준비해요. Portal의 Agent 설정에서 출입증 방식를 고르고 같은 토큰을 넣어 주세요. Portal은 <code>POST /agent/invoke</code>로 질문을 보내요.</p>
      {locked && <p className="note">평가 중에는 바꿀 수 없어요. ④ 평가 종료 뒤에 토큰을 바꿀 수 있어요.</p>}
      {token && <div className="form-stack">
        <CopyField label="Runner Bearer 토큰" value={token} onCopy={copy} />
        <p className="note">토큰은 발급 직후에만 볼 수 있어요.</p>
      </div>}
      <div className="actions">
        <Button busy={changing.busy} disabled={locked || state.loading || Boolean(state.error)} onClick={() => change(true)}>
          {state.data?.configured ? "토큰 재발급" : "토큰 발급"}
        </Button>
        {state.data?.configured && <Button className="btn btn-quiet" disabled={locked || changing.busy || state.loading || Boolean(state.error)}
          onClick={() => change(false)}>인증 해제</Button>}
      </div>
    </>
    <Status error={changing.error || copying.error} />
  </section>;
}

function ActiveSubmission({ record, onChanged, finishOnly=false }) {
  const confirm = useConfirm();
  const toast = useToast();
  const [copy, copying] = useAction(async (text) => {
    await navigator.clipboard.writeText(text);
    toast("복사했어요.");
  });
  const [finish, finishing] = useAction(async () => {
    if (!await confirm({ title: "평가 종료", ok: "평가 종료 확인",
      message: "Portal에서 평가가 완료되었는지 확인해 주세요. 평가를 종료하면 제출 잠금이 풀려요." })) return;
    try {
      await api(`${PATH}/${encodeURIComponent(record.submission_id)}/finish`, { method: "POST", body: { portal_evaluation_completed: true } });
      onChanged();
    } catch (error) {
      if (error.status === 409) { toast(error.message, true); onChanged(); }
      throw error;
    }
  });
  if (finishOnly) return <section className="block" aria-label="평가 마무리"><h2>Portal에서 평가가 끝났나요?</h2><p>평가가 끝난 뒤 눌러 주세요. 잠금이 풀리면 설정을 다시 바꿀 수 있어요.</p>{record.can_finish!==false ? <Button className="btn btn-primary" busy={finishing.busy} onClick={finish}>평가 종료</Button> : <p>제출을 잠근 사람이 평가를 종료할 수 있어요.</p>}<Status error={finishing.error}/></section>;
  const memo = `${record.work_name}  고정 기록 ${record.record_id || record.work_id}`
    .slice(0, 200).replace(/[\uD800-\uDBFF]$/, "");

  return <section className="block" aria-label="활성 제출">
    <div className="block-head">
      <h2>제출 잠금 중</h2>

    </div>
    <KvList rows={[["기록", record.record_id ? <a href={recordHref(record.record_id)}>{record.work_name}</a> : record.work_name],
      ["잠금 시각", fmtTime(record.activated_at)], ["제출 잠근 사람", creatorLabel(record.activated_by)]]} />
    <p className="notice">아래 값을 복사해 Portal에서 직접 제출하세요. Portal 평가가 끝나면 평가 종료를 선택하세요.</p>
    <p className="note">Base URL은 Portal이 질문을 보낼 이 실험실의 주소예요. 배포 버전 번호도 그대로 복사해 주세요.</p>
    <div className="submission-copy-values">
      <CopyField label="Base URL" value={record.endpoint} onCopy={copy} />
      <CopyField label="커밋 SHA" value={record.commit_sha} onCopy={copy}/>
      <p className="small faint">검색 색인 번호 <code>{record.index_version}</code></p>
      <CopyField label="메모" value={memo} onCopy={copy} multiline />
    </div>
    <Status error={finishing.error || copying.error} />
  </section>;
}

export function Submission({ active }) {
  const [opened,setOpened]=useState(null),[tokenPending,setTokenPending]=useState(false),[portalReady,setPortalReady]=useState(false);
  const params = useScreenParams(active);
  const selection = params.get("record") || "";
  const selectedSection = useRef(null);
  const focusOnArrival = useRef(true);
  const [keyRevision, setKeyRevision] = useState(0);
  const catalog = useAsync((signal) => api(PATH, { signal }), [], { enabled: active, keep: false });
  const record = catalog.data?.active;
  const runner=useAsync(signal=>api(`${PATH}/runner-bearer`,{signal}),[catalog.data],{enabled:active && Boolean(catalog.data)});
  const currentStep=record ? portalReady?4:3 : !runner.data?.configured || tokenPending?1:2;
  const openStep=opened ?? currentStep;
  const key = useAsync((signal) => api(`${PATH}/grading-key`, { signal }), [keyRevision],
    { enabled: active && Boolean(catalog.data) && !record, keep: false });
  const candidates = catalog.data?.candidates || [];
  const current = candidates.find((candidate) => candidate.record_id === selection);
  const returning = active && !record && (Boolean(selection) || params.get('step') === '2');
  useEffect(() => { if (returning) setOpened(2); }, [active, selection, params.get('step')]);
  useEffect(() => { if (!active) focusOnArrival.current = true; }, [active]);
  useEffect(() => {
    if (!active || catalog.loading || openStep !== 2 || !selectedSection.current || !focusOnArrival.current) return;
    if (!returning) {focusOnArrival.current = false;return;}
    let frame;
    const focus = () => {
      const section=selectedSection.current;
      if(!section)return;
      if(section.closest('[inert]')) {frame=requestAnimationFrame(focus);return;}
      focusOnArrival.current = false;
      section.focus({preventScroll:true});
      section.scrollIntoView({block:'start'});
    };
    frame=requestAnimationFrame(focus);
    return()=>cancelAnimationFrame(frame);
  }, [active, selection, Boolean(current), catalog.loading, Boolean(key.data), Boolean(runner.data), openStep]);

  return <section id="view-submission" className="view-section lab-page">
    <header className="page-head">
      <div><ScreenTitle>제출 설정</ScreenTitle><p>고정한 실험 기록을 그대로 잠그고 Portal에 연결해요. 배포된 코드가 기록의 코드와 같아야 해요.</p></div>
      <div className="actions"><Button className="btn btn-quiet" busy={catalog.loading} onClick={catalog.reload}>상태 새로고침</Button><Button className="btn btn-primary" onClick={()=>{const step=document.querySelector('#view-submission .submission-step-title[aria-expanded="true"]');step?.focus();step?.scrollIntoView({block:"start"});}}>지금 할 단계로</Button></div>
    </header>
    <LoadState loading={catalog.loading} error={catalog.error} retry={catalog.reload}>제출 상태를 불러오는 중이에요.</LoadState>
    <SettledContent identity={record?.submission_id || 'prepare'} ready={Boolean(catalog.data && (runner.data || runner.error) && (record || key.data || key.error))}>
      <ol className="submission-checklist">{['인증 토큰 준비','제출할 기록 잠그기','값 복사해서 Portal에 붙여 넣기','평가 종료'].map((label,i)=><li key={label} className="journey-card submission-step" data-state={i+1<currentStep?'done':i+1===currentStep?'current':'waiting'} aria-current={i+1===currentStep?'step':undefined}>
        <button type="button" className="submission-step-title" onClick={()=>setOpened(i+1)} aria-expanded={openStep===i+1}><span className="station-symbol submission-step-icon" aria-hidden="true">{i+1<currentStep?'✓':null}</span><strong>{i+1}. {label}</strong><span>{i+1<currentStep?'완료':i+1===currentStep?'지금 할 일':'대기'}</span></button>
        <div className="submission-step-body" hidden={openStep!==i+1}>
          {i===0 && <RunnerBearer locked={Boolean(record)} state={runner} onIssued={()=>setTokenPending(true)} onCopied={()=>{setTokenPending(false);setOpened(null);}}/>}
          {i===1 && (record ? <p>‘{record.work_name}’ 기록을 잠갔어요. 평가 중에는 바꿀 수 없어요.</p> : <>
            <section ref={selectedSection} tabIndex={-1} className="block submission-record-selection" aria-label="제출할 기록"><h2>제출할 기록</h2>{candidates.length ? <Field label="고정한 실험 기록" htmlFor="submission-record"><Select id="submission-record" value={current?.record_id || ''} onChange={event=>setRouteParams({record:event.target.value||null,step:2})}><option value="">기록을 선택하세요</option>{candidates.map(({record_id,title,reproduction,metrics})=><option key={record_id} value={record_id}>{title} · {reproduction==='reproduced'?'재현됨':'재현 전'} · Hit@5 {fmtMetric('hit@5',metrics?.['hit@5'])}</option>)}</Select></Field> : <p>실험 결과와 재현 상태를 확인한 뒤, 사용할 실험을 제출 후보로 고정하세요.</p>}
              {current && <p className="candidate-selection-confirmation" role="status"><strong>‘{current.title}’ 후보를 선택했습니다.</strong><span>준비 상태를 확인하고 ‘제출’에서 최종 확정하세요.</span></p>}
              {selection && !current && !catalog.loading && <p className="status-text" role="status">이 기록은 현재 제출 후보에 없습니다. 실험 결과에서 고정 상태를 확인하거나 다른 후보를 선택하세요.</p>}
              <a className="btn" href={href('records',{purpose:'submission',return_record:current?.record_id})}>{candidates.length?'실험 결과에서 다른 후보 찾기':'실험 결과에서 후보 선택'}</a>
            </section>
            {current && <Candidate key={current.record_id} recordId={current.record_id} keyConfigured={key.data?.configured} keyRevision={keyRevision} onChanged={()=>{setOpened(null);catalog.reload();}}/>}
            <GradingKey state={key} onSaved={()=>setKeyRevision(value=>value+1)}/>
            <details className="official-rules-inline"><summary>공식 채점 조건 보기</summary><OfficialRules rules={catalog.data?.rules}/></details>
          </>)}
          {i===2 && (record ? <><ActiveSubmission record={record} onChanged={catalog.reload}/><Button className="btn btn-primary submission-portal-ready" onClick={()=>{setPortalReady(true);setOpened(null);}}>Portal에 값을 붙여 넣었어요</Button></> : <p>②에서 제출할 작업을 먼저 잠가 주세요.</p>)}
          {i===3 && (record ? <ActiveSubmission record={record} onChanged={()=>{setPortalReady(false);setOpened(null);catalog.reload();}} finishOnly/> : <p>Portal 평가가 끝나면 여기서 잠금을 풀어요.</p>)}
        </div>
      </li>)}</ol>
    </SettledContent>
  </section>;
}
