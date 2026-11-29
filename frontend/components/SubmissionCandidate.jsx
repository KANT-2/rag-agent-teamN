import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api.js";
import { useAction, useAsync } from "../lib/hooks.js";
import { useJobs } from "../lib/jobs.js";
import { shortSha } from "../lib/format.js";
import { recordHref } from "../lib/records.js";
import { href } from "../lib/router.js";
import { postSubmissionChange } from "../lib/submissions.js";
import { useConfirm, useToast } from "./feedback.jsx";
import { FieldSet, OptionCard, OptionList } from "./form.jsx";
import { RecordSettings } from "./PipelineSettings.jsx";
import { Button, KvList, LoadState, Panel, SectionHeading, Status, Tag } from "./ui.jsx";

function PinnedRecord({ candidate }) {
  const [open,setOpen]=useState(false);
  return <Panel stack aria-label="고정 기록">
    <SectionHeading title="고정 기록"><a className="small" href={recordHref(candidate.record_id)}>기록 보기</a></SectionHeading>
    <KvList rows={[["기록", candidate.title], ["실행한 코드", <code>{shortSha(candidate.commit_sha)}{candidate.dirty ? " + code.diff" : ""}</code>],
      ["배포된 코드", <code>{shortSha(candidate.deployed_commit)}</code>], ["설정 해시", candidate.config_hash && <code>{candidate.config_hash}</code>]]} />
    {candidate.config && <details className="technical-details" onToggle={e=>setOpen(e.currentTarget.open)}><summary>실행 설정과 프롬프트</summary>
      {open && <>{candidate.config.cache?.enabled===false && <p className="proof-caption">제출 실행에서는 캐시를 사용하지 않습니다.</p>}
        <RecordSettings id={candidate.record_id} hasQuestions/></>}
    </details>}
  </Panel>;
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
    await api("/submissions/index", { method: "POST", body: { record_id: candidate.record_id } });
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

export function SubmissionCandidate({ recordId, keyConfigured, keyRevision, onChanged }) {
  const confirm = useConfirm();
  const toast = useToast();
  const { finished } = useJobs();
  const submitTrigger = useRef(null);
  const restoreSubmitFocus = useRef(false);
  const [index, selectIndex] = useState("");
  const details = useAsync((signal) => api(`/submissions/candidates/${encodeURIComponent(recordId)}`, { signal }), [recordId, keyRevision, finished]);
  const candidate = details.data;

  const indexes = candidate?.indexes || [];
  const selected = indexes.find(item => item.index_version === index) || indexes[0];
  const indexVersion = selected?.index_version;
  const warnings = [...(candidate?.warnings || []), ...(selected?.warnings || [])];
  const [submit, submitting] = useAction(async () => {
    if (!await confirm({ title: "제출 잠금 확인", ok: "제출 확정",
      message: `‘${candidate.title}’ 기록의 설정, 그 기록이 평가한 색인과 현재 배포 버전을 평가 종료까지 고정해요. Portal 제출은 화면에 표시되는 값으로 직접 진행해 주세요.` })) {
      restoreSubmitFocus.current = true;
      return;
    }
    await postSubmissionChange("/submissions/activate", { record_id: recordId, index_version: indexVersion }, onChanged, toast);
  });
  useEffect(() => {
    if (submitting.busy || !restoreSubmitFocus.current) return;
    restoreSubmitFocus.current = false;
    const frame = requestAnimationFrame(() => {
      if (document.activeElement === document.body) submitTrigger.current?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [submitting.busy]);
  const blocked = details.loading || Boolean(details.error) || submitting.busy;
  const submittable = candidate?.eligible && keyConfigured;
  const ready = submittable && Boolean(indexVersion);

  return <div className="form-stack">
    <LoadState loading={details.loading && !candidate} error={details.error} retry={details.reload}>고른 기록의 제출 준비 상태를 확인하는 중이에요.</LoadState>
    {candidate && <div className="submission-columns">
      <Panel stack aria-label="제출 준비 상태">
        <SectionHeading title="제출 준비"><Tag tone={submittable ? "ok" : "warn"}>
            {submittable ? "제출 가능" : "준비 필요"}
          </Tag></SectionHeading>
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
          <Button ref={submitTrigger} variant="primary" aria-haspopup="dialog" busy={submitting.busy}
            disabled={blocked || !ready} onClick={submit}>제출</Button>
          {!keyConfigured && <Button href="#submission-grading-key">채점용 키 연결</Button>}
          {!ready && <p className="note">{!keyConfigured?'채점용 키를 먼저 저장해 주세요.':!indexVersion?'색인을 먼저 준비해 주세요.':'위의 준비 필요 항목을 먼저 해결해 주세요.'}</p>}
        </div>
      </Panel>
      <PinnedRecord candidate={candidate} />
    </div>}
  </div>;
}
