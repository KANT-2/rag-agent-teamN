import { Term } from "../components/Glossary.jsx";
import { creatorLabel } from "../lib/format.js";
import { Field, FieldNote, FieldSet, OptionCard, OptionList, Select, TextArea, TextInput } from "../components/form.jsx";
import { useState } from "react";
import { useConfirm, useToast } from "../components/feedback.jsx";
import { RawData } from "../components/previews.jsx";
import { Button, Empty, KvList, LoadState, ScreenTitle, Status, Tag } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { fmtTime } from "../lib/format.js";
import { PART_LABELS } from "../lib/labels.js";
import { useAction, useAsync } from "../lib/hooks.js";
import { operatorIndex, partSummary } from "../lib/pipeline.js";
import { operators } from "../lib/resources.js";

const PATH = "/submissions";

function OfficialRules({ rules }) {
  if (!rules) return null;
  return <section className="block" aria-label="공식 채점 조건">
    <h2>공식 채점 조건</h2>
    <FieldNote>공식 기준 안내예요. 작업의 추가 문서를 제한하지 않으며, 기준과의 차이는 경고로 보여 줘요.</FieldNote>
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

  return <section className="block" aria-label="채점용 OpenAI 키">
    <div className="block-head"><h2>채점용 OpenAI 키</h2>
      {state.data && <Tag className={state.data.configured ? "tag-ok" : "tag-warn"}>
        {state.data.configured ? "키 저장됨" : "키 필요"}
      </Tag>}
    </div>
    <LoadState loading={state.loading} error={state.error} retry={state.reload}>채점용 키 상태를 확인하는 중이에요.</LoadState>
    {state.data && <form className="inline-form submission-key-form" onSubmit={(event) => {
      event.preventDefault();
      save(event.currentTarget);
    }}>
      <Field label="채점용 OpenAI API 키"><TextInput name="key" type="password" autoComplete="new-password" spellCheck={false} maxLength={512}
          required disabled={action.busy} />
      </Field>
      <Button type="submit" busy={action.busy}>{state.data.configured ? "키 변경" : "키 저장"}</Button>
    </form>}
    <Status error={action.error} />
  </section>;
}

function CandidateSettings({ candidate }) {
  const { data: catalog } = operators.use();
  const ops = operatorIndex(catalog);
  const { config, source_files: filenames, revision } = candidate;
  return <section className="block" aria-label="작업 설정">
    <div className="block-head"><h2>작업 설정</h2><span className="small faint">버전 {revision}</span></div>
    <KvList rows={[["원본 문서", filenames.join(", ")], ...["parse", "chunking", "retrieval"].map((key) =>
      [PART_LABELS[key], config && partSummary(ops, key, config)])]} />
    {config && <RawData summary="전체 작업 설정" data={config} />}
  </section>;
}

function IndexOptions({ indexes, selected, onSelect, disabled }) {
  return <FieldSet disabled={disabled} legend="제출에 사용할 색인">
    <OptionList>
      {indexes.map((index) => <OptionCard key={index.index_version} name="submission-index" value={index.index_version}
        checked={selected === index.index_version} onChange={() => onSelect(index.index_version)} code={index.scope === "work" ? "이 작업의 검색 색인" : "팀이 준비한 검색 색인"}
        summary={<>
          <span>{[index.scope === "work" ? "현재 작업 색인" : "공유 색인",
            index.documents?.length && `문서 ${index.documents.length}개`, index.created_at && fmtTime(index.created_at),
            index.chunk_count != null && `청크 ${index.chunk_count.toLocaleString("ko")}개`,
            index.embedding_dim != null && `${index.embedding_dim.toLocaleString("ko")}차원`].filter(Boolean).join(" · ")}</span>
          {index.documents?.length > 0 && <span>{index.documents.join(", ")}</span>}
        </>} />)}
    </OptionList>
  </FieldSet>;
}

function Candidate({ workId, revision, keyConfigured, keyRevision, onChanged }) {
  const confirm = useConfirm();
  const toast = useToast();
  const [index, selectIndex] = useState("");
  const details = useAsync((signal) => api(`${PATH}/candidates/${encodeURIComponent(workId)}`, { signal }), [workId, revision, keyRevision]);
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
      message: `‘${candidate.name}’의 작업 설정, 인덱스 ${indexVersion}, 현재 배포 버전을 평가 종료까지 고정해요. Portal 제출은 화면에 표시되는 값으로 직접 진행해 주세요.` })) return;
    await api(`${PATH}/activate`, { method: "POST",
      body: { work_id: workId, revision: candidate.revision, index_version: indexVersion } }).catch(refreshOnConflict);
    onChanged();
  });
  const blocked = details.loading || Boolean(details.error) || submitting.busy;

  return <div className="form-stack">
    <LoadState loading={details.loading} error={details.error} retry={details.reload}>선택한 작업의 제출 준비 상태를 확인하는 중이에요.</LoadState>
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
        {warnings.length > 0 && <section aria-label="제출 호환성 경고" className="note">
          <strong>확인 사항 · 제출을 막지 않아요</strong>
          <ul>{warnings.map(({ code, message }) => <li key={code}>{message}</li>)}</ul>
        </section>}
        {indexes.length > 0 ? <IndexOptions indexes={indexes} selected={indexVersion} onSelect={selectIndex} disabled={blocked} />
          : <Empty>완료된 작업 색인을 선택할 수 없어요. 단계별 RAG에서 임베딩을 완료하세요.</Empty>}
        <Status error={submitting.error} />
        <div className="actions">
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
    <Field label={label}>{multiline ? <TextArea readOnly rows={4} value={value} onFocus={select} />
        : <TextInput monospace readOnly value={value} onFocus={select} />}
    </Field>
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
    toast("Runner 토큰을 복사했어요.");
  });

  return <section className="block" aria-label="Runner 인증">
    <div className="block-head">
      <h2>Runner 인증</h2>
      {state.data && <Tag className={state.data.configured ? "tag-ok" : ""}>
        {state.data.configured ? "Bearer" : "인증 없음"}
      </Tag>}
    </div>
    <LoadState loading={state.loading} error={state.error} retry={state.reload}>Runner 인증 상태를 확인하는 중이에요.</LoadState>
    {state.data && <>
      <p className="note">토큰을 발급하면 <code>POST /agent/invoke</code>에 Bearer 인증이 적용됩니다.
        Portal의 <strong>Agent 설정</strong>에서 Bearer를 선택하고 토큰을 등록하세요.</p>
      {locked && <p className="note">평가 종료 후에 인증 방식을 변경할 수 있어요.</p>}
      {token && <div className="form-stack">
        <CopyField label="Runner Bearer 토큰" value={token} onCopy={copy} />
        <p className="note">토큰은 발급 직후에만 볼 수 있어요.</p>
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
    toast("복사했어요.");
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
      ["잠금 시각", fmtTime(record.activated_at)], ["제출 잠근 사람", creatorLabel(record.activated_by)]]} />
    <p className="notice">아래 값을 복사해 Portal에서 직접 제출하세요. Portal 평가가 끝나면 평가 종료를 선택하세요.</p>
    <div className="submission-copy-values">
      <CopyField label="Base URL" value={record.endpoint} onCopy={copy} />
      <CopyField label="커밋 SHA" value={record.commit_sha} onCopy={copy} />
      <CopyField label="메모" value={memo} onCopy={copy} multiline />
    </div>
    <Status error={finishing.error || copying.error} />
  </section>;
}

export function Submission({ active }) {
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
      <ScreenTitle><Term name="submission" /></ScreenTitle>
      <Button className="btn btn-quiet" busy={catalog.loading} onClick={catalog.reload}>상태 새로고침</Button>
    </header>
    <LoadState loading={catalog.loading} error={catalog.error} retry={catalog.reload}>제출 상태를 불러오는 중이에요.</LoadState>
    {!catalog.data && <div className="submission-skeleton" role="status" aria-label="제출 준비">제출 준비 상태를 확인하고 있어요.</div>}
    {active && catalog.data && <RunnerBearer locked={Boolean(record)} version={catalog.data} />}
    {active && catalog.data && (record ? <ActiveSubmission key={record.submission_id} record={record} onChanged={catalog.reload} /> : <>
      <div className="submission-columns">
        <section className="block" aria-label="제출할 작업">
          <h2>제출할 작업</h2>
          {candidates.length ? <Field label="저장된 단계별로 만들기" htmlFor="submission-work">
            <Select id="submission-work" value={current?.work_id || ""} onChange={(event) => setSelection(event.target.value)}>
              <option value="">작업을 선택하세요</option>
              {candidates.map(({ work_id, name, revision }) => <option key={work_id} value={work_id}>{name} · 버전 {revision}</option>)}
            </Select>
          </Field> : <Empty>제출할 단계별로 만들기이 없어요.</Empty>}
        </section>
        <OfficialRules rules={catalog.data.rules} />
      </div>
      <GradingKey state={key} onSaved={() => setKeyRevision((value) => value + 1)} />
      {current && <Candidate key={current.work_id} workId={current.work_id} revision={current.revision} keyConfigured={key.data?.configured}
        keyRevision={keyRevision} onChanged={catalog.reload} />}
    </>)}
  </section>;
}
