import { useState } from "react";
import { Modal } from "../Modal.jsx";
import { Button, Status } from "../ui.jsx";
import { Field, TextInput } from "../form.jsx";
import { api } from "../../lib/api.js";
import { useAction, useAsync, usePoll } from "../../lib/hooks.js";
import { href } from "../../lib/router.js";
import { watchJob } from "../../lib/jobs.js";

export function RemoteLabSettings({ active = true }) {
  const saved = useAsync(signal => api("/remote-sync/settings", { signal }), [], { enabled: active });
  const [draft, setDraft] = useState({});
  const [key, setKey] = useState("");
  const value = name => draft[name] ?? saved.data?.[name] ?? "";
  const [save, saving] = useAction(async () => {
    await api("/remote-sync/settings", { method: "PUT", body: { url: value("url"), device: value("device"), key } });
    setKey(""); saved.reload(); return "원격 연결을 이 로컬 서버에 암호화해 저장했어요.";
  });
  const [remove, removing] = useAction(async () => {
    await api("/remote-sync/settings", { method: "DELETE" });
    setDraft({}); setKey(""); saved.reload();
  });
  return <section className="block" aria-labelledby="remote-lab-title">
    <h2 id="remote-lab-title">원격 실험실</h2>
    <p className="note">로컬에서 만든 결과와 벡터를 팀 실험실에 올려요. PDF 원본은 보내지 않아요. 저장한 키는 이 서버가 업로드할 때만 사용해요.</p>
    <form className="form-stack" onSubmit={event => { event.preventDefault(); save(); }}>
      <Field label="원격 주소"><TextInput type="url" value={value("url")} required maxLength={1000} placeholder="https://lab.example.com"
        onChange={e => setDraft(d => ({ ...d, url: e.target.value }))} /></Field>
      <Field label="장비 이름"><TextInput value={value("device")} required maxLength={120} placeholder="민수의 노트북"
        onChange={e => setDraft(d => ({ ...d, device: e.target.value }))} /></Field>
      <Field label="원격 개인 API 키"><TextInput type="password" autoComplete="off" value={key} required maxLength={512} placeholder="rlab_…"
        onChange={e => setKey(e.target.value)} /></Field>
      {saved.data?.configured && <p className="note">저장된 키가 있어요. 바꿀 때는 새 키를 입력해 주세요.</p>}
      <div className="actions"><Button type="submit" busy={saving.busy}>연결 저장</Button>
        {saved.data?.configured && <Button busy={removing.busy} onClick={remove}>연결 지우기</Button>}</div>
    </form>
    <Status loading={saved.loading} error={saved.error || saving.error || removing.error}>{saving.result}</Status>
  </section>;
}

function UploadDialog({ item, close }) {
  const [pushId, setPushId] = useState(null);
  const check = useAsync(signal => api("/remote-sync/check", { signal, method: "POST", body: { items: [item] } }), [item]);
  const [upload, uploading] = useAction(async () => {
    const result = await api(`/remote-sync/pushes/${encodeURIComponent(check.data.push_id)}`, { method: "POST" });
    setPushId(result.push_id);
  });
  const progress = useAsync(signal => api(`/remote-sync/pushes/${encodeURIComponent(pushId)}`, { signal }), [pushId], { enabled: Boolean(pushId) });
  usePoll(progress, Boolean(pushId) && !["done", "failed", "cancelled"].includes(progress.data?.job?.status), 2000);
  const job = progress.data?.job, measure = job?.progress;
  return <Modal open id="remote-upload" onClose={close} title="원격에 올리기">
    <p>필요한 파싱·청킹·벡터와 실험 기록을 함께 올려요.</p>
    <Status loading={check.loading} error={check.error}>{check.loading ? "원격에서 받을 수 있는지 점검하고 있어요." : check.data?.message}</Status>
    {check.data?.problems?.map(p => <p className="notice" key={p}>{p}</p>)}
    {check.data?.warnings?.map(p => <p className="note" key={p}>{p}</p>)}
    {check.error && <p><a href={href("settings")}>설정에서 원격 주소와 키 확인하기</a></p>}
    {!pushId && <div className="actions"><Button className="btn btn-primary" disabled={!check.data?.ok} busy={uploading.busy} onClick={upload}>확인하고 올리기</Button>
      <Button onClick={check.reload} disabled={uploading.busy}>다시 점검</Button></div>}
    <Status error={uploading.error || progress.error} loading={uploading.busy}>{uploading.busy ? "벡터를 포함한 묶음을 보내고 있어요." : job?.error || progress.data?.error || measure?.message}</Status>
    {measure?.total > 0 && <progress aria-label="원격 가져오기 진행" max={measure.total} value={measure.completed || 0} />}
    {job && <p role="status">{job.status === "done" ? "원격에 올렸어요. 점수는 ‘로컬 점수’로 표시돼요." : job.status === "failed" ? "가져오기가 멈췄어요. 위 원인을 확인해 주세요." : "원격 작업 큐에서 가져오고 있어요."}</p>}
    {progress.error && <Button onClick={progress.reload}>진행 상태 다시 확인</Button>}
    {progress.data?.result_link && <a className="btn btn-primary" href={progress.data.result_link} target="_blank" rel="noopener noreferrer">원격 결과 열기</a>}
    {progress.data?.link && <a className="btn" href={progress.data.link} target="_blank" rel="noopener noreferrer">원격 작업과 결과 열기</a>}
  </Modal>;
}

export function ImportBadge({ source }) {
  if (!source) return null;
  return <p className="small faint">로컬에서 가져옴 · {source.device} · {source.uploader} · {(source.git_sha || "커밋 정보 없음").slice(0, 8)}
    {source.score_origin === "local" && <strong> · 로컬 점수</strong>}</p>;
}

export function RemoteResultTools({ kind, recordId, recordKind, score = false }) {
  const [open, setOpen] = useState(false);
  const exportKind = recordKind === "index" ? "index" : recordKind === "work" ? "output" : recordKind === "archive" && kind === "parsing" ? "artifact" : kind;
  const source = useAsync(signal => api("/remote-sync/provenance", { signal, query: { kind, record_id: recordId } }), [kind, recordId]);
  const [rescore, rescoring] = useAction(async () => {
    const result = await api(`/remote-sync/rescore/${encodeURIComponent(recordId)}`, { method: "POST", sendKey: true });
    watchJob(result.job_id); return result;
  });
  return <div onClick={e => e.stopPropagation()}>
    <ImportBadge source={source.data} />
    <div className="actions"><Button className="btn btn-quiet btn-sm" onClick={() => setOpen(true)}>원격에 올리기</Button>
      {score && source.data && <Button className="btn btn-quiet btn-sm" busy={rescoring.busy} onClick={rescore}>원격에서 다시 채점</Button>}</div>
    <Status error={rescoring.error} />
    {rescoring.result && <a href={href("experiments", { exp: rescoring.result.experiment_id })}>원격 재채점 실험 열기</a>}
    {open && <UploadDialog item={`${exportKind}:${recordId}`} close={() => setOpen(false)} />}
  </div>;
}


export function ImportedResults({ items = [] }) {
  const screens = {experiment:["experiments","exp"], index:["embedding","version","index"],
    embedding:["embedding","version","version"], chunking:["chunking","version","version"],
    parsing:["pdf","version","version"], work:["rag-work","work"]};
  const labels = {experiment:"실험",index:"색인",embedding:"임베딩",chunking:"청킹",parsing:"파싱",work:"단계별 작업"};
  const visible = items.map(i => ({...i, kind:i.kind || i.key?.split(":")[0]})).filter(i => screens[i.kind]);
  if (!visible.length) return null;
  return <div className="form-stack"><p>가져온 결과</p>{visible.slice(0, 30).map(i => {
    const [screen,param,kind] = screens[i.kind];
    return <a key={`${i.kind}:${i.target_id}`} href={href(screen,{[param]:i.target_id,kind})}>{labels[i.kind]} · {i.target_id}</a>;
  })}</div>;
}
