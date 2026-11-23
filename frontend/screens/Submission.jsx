import { useEffect, useState } from "react";
import { useConfirm, useToast } from "../components/feedback.jsx";
import { RawData } from "../components/previews.jsx";
import { Button, Empty, KvList, LoadState, Status, StatusTag, Tag } from "../components/ui.jsx";
import { api, useWorkingOpenAIKey, useSession } from "../lib/api.js";
import { fmtTime } from "../lib/format.js";
import { useAction, useAsync } from "../lib/hooks.js";
import { operatorIndex, partSummary } from "../lib/pipeline.js";
import { operators } from "../lib/resources.js";

const PATH = "/submissions";
const JOB_LABELS = { queued: "빌드 대기", running: "빌드 중", done: "빌드 완료", failed: "빌드 실패", cancelled: "빌드 취소" };
const pending = (job) => job?.status === "queued" || job?.status === "running";

function OfficialRules({ rules }) {
  if (!rules) return null;
  return <section className="block" aria-label="공식 채점 조건">
    <h2>공식 채점 조건</h2>
    <KvList rows={[
      ["답변 모델", rules.generation_model],
      ["임베딩 모델", rules.embedding_model],
      ["임베딩 차원", rules.embedding_dimensions?.toLocaleString("ko")],
    ]} />
    {rules.documents?.length > 0 && <ul className="rows submission-official-docs" aria-label="공식 PDF">
      {rules.documents.map((document) => <li key={document.document_id}>
        <span>{document.file_name}</span><span className="small faint">{document.pages}쪽</span>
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
    if (result.configured) toast("채점용 API 키를 저장했습니다.");
  });

  return <section className="block" aria-label="채점용 OpenAI 키">
    <div className="block-head"><h2>채점용 OpenAI 키</h2>
      {state.data && <Tag className={state.data.configured ? "tag-ok" : "tag-warn"}>
        {state.data.configured ? "키 저장됨" : "키 필요"}
      </Tag>}
    </div>
    <LoadState loading={state.loading} error={state.error} retry={state.reload}>채점용 키 상태를 확인하는 중입니다.</LoadState>
    {state.data && <form className="inline-form submission-key-form" onSubmit={(event) => {
      event.preventDefault();
      save(event.currentTarget);
    }}>
      <label className="inline-label">채점용 OpenAI API 키
        <input name="key" type="password" autoComplete="new-password" spellCheck={false} maxLength={512}
          required disabled={action.busy} />
      </label>
      <Button type="submit" busy={action.busy}>{state.data.configured ? "키 변경" : "키 저장"}</Button>
    </form>}
    <Status error={action.error} />
  </section>;
}

function CandidateSettings({ candidate }) {
  const { data: catalog } = operators.use();
  const ops = operatorIndex(catalog);
  const { config, source_file: filename, revision } = candidate;
  return <section className="block" aria-label="작업 설정">
    <div className="block-head"><h2>작업 설정</h2><span className="small faint">버전 {revision}</span></div>
    <KvList rows={[["원본 문서", filename], ...["parse", "chunking", "retrieval"].map((key, index) =>
      [["파싱", "청킹", "검색"][index], config && partSummary(ops, key, config)])]} />
    {config && <RawData summary="전체 작업 설정" data={config} />}
  </section>;
}

function IndexOptions({ indexes, selected, onSelect, disabled }) {
  return <fieldset className="form-stack submission-index-picker" disabled={disabled}>
    <legend>공유 인덱스 버전</legend>
    {indexes.map((index) => <label className="submission-index-option" key={index.index_version}>
      <input type="radio" name="submission-index" value={index.index_version} checked={selected === index.index_version}
        onChange={() => onSelect(index.index_version)} />
      <span><code>{index.index_version}</code>
        <span className="small faint">{[index.created_at && fmtTime(index.created_at),
          index.chunk_count != null && `청크 ${index.chunk_count.toLocaleString("ko")}개`,
          index.embedding_dim != null && `${index.embedding_dim.toLocaleString("ko")}차원`].filter(Boolean).join(" · ")}</span>
      </span>
    </label>)}
  </fieldset>;
}

function BuildStatus({ job }) {
  const progress = job.progress;
  const text = typeof progress === "string" ? progress : progress?.message;
  const measured = progress?.total > 0 && progress.completed != null;
  return <div className="form-stack submission-build-status" role="status">
    <div className="actions"><StatusTag status={job.status} label={JOB_LABELS[job.status]} />
      {pending(job) && text && <span className="small faint">{text}</span>}</div>
    {pending(job) && <progress aria-label="공유 인덱스 빌드 진행" max={progress?.total || 1}
      value={measured ? progress.completed : undefined} />}
    {job.error && <Status error={job.error} />}
  </div>;
}

function Candidate({ workId, keyConfigured, keyRevision, onChanged, onAccess }) {
  const confirm = useConfirm();
  const toast = useToast();
  const labKey = useWorkingOpenAIKey();
  const session = useSession();
  const hasIndexCredentials = Boolean(labKey || session.server_openai);
  const [index, selectIndex] = useState("");
  const [queuedId, setQueuedId] = useState(null);
  const [finishedJob, setFinishedJob] = useState(null);
  const details = useAsync((signal) => api(`${PATH}/candidates/${encodeURIComponent(workId)}`, { signal }), [workId, keyRevision]);
  const candidate = details.data;
  const reported = candidate?.index_job;
  const trackedId = queuedId || (pending(reported) && reported.job_id !== finishedJob?.job_id ? reported.job_id : null);
  const job = useAsync((signal) => api(`/jobs/${encodeURIComponent(trackedId)}`, { signal }), [trackedId], { enabled: Boolean(trackedId) });
  const tracked = trackedId && job.data?.job_id === trackedId ? job.data : null;
  const currentJob = tracked || (trackedId && { job_id: trackedId, status: "queued" }) || finishedJob || reported;

  useEffect(() => {
    if (!trackedId || job.loading || job.error || (tracked && !pending(tracked))) return undefined;
    const timer = setTimeout(job.reload, 3000);
    return () => clearTimeout(timer);
  }, [trackedId, tracked, job.loading, job.error, job.reload]);

  useEffect(() => {
    if (!tracked || pending(tracked)) return;
    setFinishedJob(tracked);
    setQueuedId(null);
    details.reload();
  }, [tracked, details.reload]);

  const refreshOnConflict = (error) => {
    if (error.status === 409) {
      toast(error.message, true);
      onChanged();
    }
    throw error;
  };
  const [build, building] = useAction(async () => {
    const response = await api(`${PATH}/index`, { method: "POST", sendKey: true,
      body: { work_id: workId, revision: candidate.revision } })
      .catch(refreshOnConflict);
    setFinishedJob(null);
    setQueuedId(response.job_id);
  });
  const indexes = candidate?.indexes || [];
  const indexVersion = indexes.find((item) => item.index_version === index)?.index_version || indexes[0]?.index_version;
  const [submit, submitting] = useAction(async () => {
    if (!await confirm({ title: "제출 잠금 확인", ok: "제출 확정",
      message: `‘${candidate.name}’의 작업 설정, 인덱스 ${indexVersion}, 현재 배포 버전을 평가 종료까지 고정합니다. Portal 제출은 화면에 표시되는 값으로 직접 진행해 주세요.` })) return;
    await api(`${PATH}/activate`, { method: "POST",
      body: { work_id: workId, revision: candidate.revision, index_version: indexVersion } }).catch(refreshOnConflict);
    onChanged();
  });
  const blocked = details.loading || Boolean(details.error) || Boolean(trackedId) || Boolean(job.error) || submitting.busy || building.busy;

  return <div className="form-stack">
    <LoadState loading={details.loading} error={details.error} retry={details.reload}>선택한 작업의 제출 준비 상태를 확인하는 중입니다.</LoadState>
    {candidate && <div className="submission-columns">
      <CandidateSettings candidate={candidate} />
      <section className="block" aria-label="제출 준비 상태">
        <div className="block-head"><h2>제출 준비</h2>
          <Tag className={candidate.eligible && keyConfigured ? "tag-ok" : "tag-warn"}>
            {candidate.eligible && keyConfigured ? "제출 가능" : "준비 필요"}
          </Tag>
        </div>
        {candidate.issues?.length > 0 && <ul className="submission-issues">
          {candidate.issues.map(({ code, message }) => <li key={`${code}-${message}`}>{message}</li>)}
        </ul>}
        {indexes.length > 0 ? <IndexOptions indexes={indexes} selected={indexVersion} onSelect={selectIndex} disabled={blocked} />
          : <Empty>제출에 사용할 공유 인덱스가 없습니다.</Empty>}
        {currentJob && <BuildStatus job={currentJob} />}
        {trackedId && <LoadState loading={job.loading && !tracked} error={job.error} retry={job.reload}>빌드 상태를 확인하는 중입니다.</LoadState>}
        {candidate.can_build_index && !hasIndexCredentials && !trackedId && <p className="note">
          인덱스 빌드용 OpenAI 키를 <button className="link-btn" type="button" onClick={onAccess}>접속 설정</button>에서 입력하세요.
        </p>}
        <Status error={building.error || submitting.error} />
        <div className="actions">
          {candidate.can_build_index && <Button busy={building.busy} disabled={blocked || !hasIndexCredentials} onClick={build}>후보 인덱스 빌드</Button>}
          <Button className="btn btn-primary" aria-haspopup="dialog" busy={submitting.busy}
            disabled={blocked || !candidate.eligible || !indexVersion || !keyConfigured} onClick={submit}>제출</Button>
        </div>
      </section>
    </div>}
  </div>;
}

function CopyField({ label, value, onCopy, multiline = false }) {
  const select = (event) => event.currentTarget.select();
  return <div className="submission-copy-field">
    <label className="field">{label}
      {multiline ? <textarea readOnly rows={4} value={value} onFocus={select} />
        : <input readOnly value={value} onFocus={select} />}
    </label>
    <Button className="btn btn-sm" disabled={!value} onClick={() => onCopy(value)}>{label} 복사</Button>
  </div>;
}

function RunnerBearer({ locked, version }) {
  const confirm = useConfirm();
  const toast = useToast();
  const path = `${PATH}/runner-bearer`;
  const state = useAsync((signal) => api(path, { signal }), [version]);
  const [token, setToken] = useState("");
  const [change, changing] = useAction(async (enable) => {
    if (state.data.configured && !await confirm(enable
      ? { title: "Runner 토큰 재발급", message: "기존 토큰은 즉시 만료됩니다. Portal에 새 토큰을 등록하세요.", ok: "재발급" }
      : { title: "Runner 인증 해제", message: "Runner API가 토큰 없이 요청을 받도록 바뀝니다. Portal에서도 인증 없음을 선택하세요.", ok: "인증 해제" })) return;

    if (enable) {
      const result = await api(path, { method: "POST" });
      setToken(result.token);
    } else {
      await api(path, { method: "DELETE", as: "none" });
      setToken("");
    }
    state.reload();
  });
  const [copy, copying] = useAction(async (value) => {
    await navigator.clipboard.writeText(value);
    toast("Runner 토큰을 복사했습니다.");
  });

  return <section className="block" aria-label="Runner 인증">
    <div className="block-head">
      <h2>Runner 인증</h2>
      {state.data && <Tag className={state.data.configured ? "tag-ok" : ""}>
        {state.data.configured ? "Bearer" : "인증 없음"}
      </Tag>}
    </div>
    <LoadState loading={state.loading} error={state.error} retry={state.reload}>Runner 인증 상태를 확인하는 중입니다.</LoadState>
    {state.data && <>
      <p className="note">토큰을 발급하면 <code>POST /agent/invoke</code>에 Bearer 인증이 적용됩니다.
        Portal의 <strong>Agent 설정</strong>에서 Bearer를 선택하고 토큰을 등록하세요.</p>
      {locked && <p className="note">평가 종료 후에 인증 방식을 변경할 수 있습니다.</p>}
      {token && <div className="form-stack">
        <CopyField label="Runner Bearer 토큰" value={token} onCopy={copy} />
        <p className="note">토큰은 발급 직후에만 볼 수 있습니다.</p>
      </div>}
      <div className="actions">
        <Button busy={changing.busy} disabled={locked || state.loading || Boolean(state.error)} onClick={() => change(true)}>
          {state.data.configured ? "토큰 재발급" : "토큰 발급"}
        </Button>
        {state.data.configured && <Button className="btn btn-quiet" disabled={locked || changing.busy || state.loading || Boolean(state.error)}
          onClick={() => change(false)}>인증 해제</Button>}
      </div>
    </>}
    <Status error={changing.error || copying.error} />
  </section>;
}

function ActiveSubmission({ record, onChanged }) {
  const confirm = useConfirm();
  const toast = useToast();
  const [copy, copying] = useAction(async (text) => {
    await navigator.clipboard.writeText(text);
    toast("복사했습니다.");
  });
  const [finish, finishing] = useAction(async () => {
    if (!await confirm({ title: "평가 종료", ok: "평가 종료 확인",
      message: "Portal에서 평가가 완료되었는지 확인해 주세요. 평가를 종료하면 제출 잠금이 풀립니다." })) return;
    try {
      await api(`${PATH}/${encodeURIComponent(record.submission_id)}/finish`, { method: "POST", body: { portal_evaluation_completed: true } });
      onChanged();
    } catch (error) {
      if (error.status === 409) { toast(error.message, true); onChanged(); }
      throw error;
    }
  });
  const memo = `${record.work_name} · 작업 버전 ${record.revision} · 인덱스 ${record.index_version}`
    .slice(0, 200).replace(/[\uD800-\uDBFF]$/, "");

  return <section className="block" aria-label="활성 제출">
    <div className="block-head">
      <h2>제출 잠금 중</h2>
      {record.can_finish !== false && <Button busy={finishing.busy} aria-haspopup="dialog" onClick={finish}>평가 종료</Button>}
    </div>
    <KvList rows={[["작업", record.work_name], ["작업 버전", record.revision], ["공유 인덱스", record.index_version],
      ["잠금 시각", fmtTime(record.activated_at)], ["제출 잠근 사람", record.activated_by]]} />
    <p className="notice">아래 값을 복사해 Portal에서 직접 제출하세요. Portal 평가가 끝나면 평가 종료를 선택하세요.</p>
    <div className="submission-copy-values">
      <CopyField label="Base URL" value={record.endpoint} onCopy={copy} />
      <CopyField label="커밋 SHA" value={record.commit_sha} onCopy={copy} />
      <CopyField label="메모" value={memo} onCopy={copy} multiline />
    </div>
    <Status error={finishing.error || copying.error} />
  </section>;
}

export function Submission({ active, onAccess }) {
  const [selection, setSelection] = useState("");
  const [keyRevision, setKeyRevision] = useState(0);
  const catalog = useAsync((signal) => api(PATH, { signal }), [], { enabled: active, keep: false });
  const record = catalog.data?.active;
  const key = useAsync((signal) => api(`${PATH}/grading-key`, { signal }), [keyRevision],
    { enabled: active && Boolean(catalog.data) && !record, keep: false });
  const candidates = catalog.data?.candidates || [];
  const current = candidates.find((candidate) => candidate.work_id === selection);

  return <section id="view-submission" className="view-section">
    <header className="page-head">
      <h1 tabIndex={-1}>제출</h1>
      <Button className="btn btn-quiet" busy={catalog.loading} onClick={catalog.reload}>상태 새로고침</Button>
    </header>
    <LoadState loading={catalog.loading} error={catalog.error} retry={catalog.reload}>제출 상태를 불러오는 중입니다.</LoadState>
    {active && catalog.data && <RunnerBearer locked={Boolean(record)} version={catalog.data} />}
    {active && catalog.data && (record ? <ActiveSubmission key={record.submission_id} record={record} onChanged={catalog.reload} /> : <>
      <div className="submission-columns">
        <section className="block" aria-label="제출할 작업">
          <h2>제출할 작업</h2>
          {candidates.length ? <div className="field"><label htmlFor="submission-work">저장된 단계별 RAG 작업</label>
            <select id="submission-work" value={current?.work_id || ""} onChange={(event) => setSelection(event.target.value)}>
              <option value="">작업을 선택하세요</option>
              {candidates.map(({ work_id, name, revision }) => <option key={work_id} value={work_id}>{name} · 버전 {revision}</option>)}
            </select>
          </div> : <Empty>제출할 단계별 RAG 작업이 없습니다.</Empty>}
        </section>
        <OfficialRules rules={catalog.data.rules} />
      </div>
      <GradingKey state={key} onSaved={() => setKeyRevision((value) => value + 1)} />
      {current && <Candidate key={current.work_id} workId={current.work_id} keyConfigured={key.data?.configured}
        keyRevision={keyRevision} onChanged={catalog.reload} onAccess={onAccess} />}
    </>)}
  </section>;
}
