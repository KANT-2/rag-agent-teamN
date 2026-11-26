import { remoteConnection } from '../../lib/resources.js';
import { useEffect, useState } from "react";
import { useConfirm } from '../feedback.jsx';
import { creatorLabel } from '../../lib/format.js';
import { Modal } from "../Modal.jsx";
import { Button, Status } from "../ui.jsx";
import { Field, TextInput } from "../form.jsx";
import { api } from "../../lib/api.js";
import { useAction, useAsync, usePoll } from "../../lib/hooks.js";
import { href } from "../../lib/router.js";
import { watchJob } from "../../lib/jobs.js";

const dateLabel=value=>value?new Date(value).toLocaleDateString('ko-KR',{month:'2-digit',day:'2-digit'}):'확인 중';
function keyGuideUrl(value) {
  try {const url=new URL(value);if(!['http:','https:'].includes(url.protocol) || url.username || url.password)return null;return url.origin+'/settings#personal-api-key';}catch{return null;}
}

export function PersonalApiKeySettings({active=true}) {
  const saved=useAsync(signal=>api('/api-key',{signal}),[],{enabled:active});
  const confirm=useConfirm(),[secret,setSecret]=useState('');
  const [issue,issuing]=useAction(async()=>{
    if(saved.data?.exists && !await confirm({title:'개인 키 다시 발급',message:'기존 키를 쓰던 다른 실험실은 새 키를 저장해야 해요.',ok:'새 키 발급'}))return;
    const result=await api('/api-key',{method:'POST'});setSecret(result.key);saved.reload();
  });
  const [copy,copying]=useAction(async()=>{await navigator.clipboard.writeText(secret);return '개인 키를 복사했어요.';});
  useEffect(()=>{if(!active)setSecret('');else if(location.hash==='#personal-api-key')document.getElementById('personal-api-key')?.scrollIntoView({block:'start'});},[active]);
  return <section className="block personal-api-key" id="personal-api-key" aria-labelledby="personal-api-key-title"><h2 id="personal-api-key-title">다른 실험실에서 쓸 개인 API 키</h2>
    <p className="note">이 실험실에 결과를 올릴 때 쓰는 출입증이에요. 원격 실험실의 이 화면에서 키를 발급하고, 로컬의 원격 연결에 붙여 넣어요.</p>
    <p className="personal-key-status">{saved.loading?'키 상태를 확인하고 있어요.':saved.data?.exists?`발급된 키가 있어요 · ${saved.data.expired?'만료됐어요':'만료 '+dateLabel(saved.data.expires_at)}`:'아직 발급한 개인 키가 없어요.'}</p>
    <Button className="btn" disabled={saved.loading || Boolean(saved.error)} busy={issuing.busy} onClick={issue}>{saved.data?.exists?'개인 키 다시 발급':'개인 키 발급'}</Button>
    {secret && <div className="form-stack"><p>지금 한 번만 확인할 수 있어요. 필요한 곳에 붙여 넣어 주세요.</p><Field label="새 개인 API 키"><TextInput type="password" readOnly value={secret} autoComplete="off"/></Field><div className="actions"><Button onClick={copy}>개인 키 복사</Button><Button onClick={()=>setSecret('')}>키 표시 닫기</Button></div></div>}
    <Status error={saved.error || issuing.error || copying.error}>{copying.result}</Status>
  </section>;
}

export function RemoteLabSettings({ active = true }) {
  const saved = remoteConnection.use();
  const [draft, setDraft] = useState({});
  const [key, setKey] = useState("");
  const [connected,setConnected]=useState(null);
  const value = name => draft[name] ?? saved.data?.[name] ?? "";
  const guide=keyGuideUrl(value('url'));
  const modified=Boolean(key || value('url')!==(saved.data?.url || '') || value('device')!==(saved.data?.device || ''));
  const [connect,connecting]=useAction(async()=>{setConnected(null);const result=await api('/remote-sync/connection-test',{method:'POST'});setConnected(result);});
  const [save, saving] = useAction(async () => {
    await api("/remote-sync/settings", { method: "PUT", body: { url: value("url"), device: value("device"), key } });
    setKey("");setConnected(null);connecting.reset(); remoteConnection.reload(); return "원격 연결을 이 로컬 서버에 암호화해 저장했어요.";
  });
  const [remove, removing] = useAction(async () => {
    await api("/remote-sync/settings", { method: "DELETE" });
    setDraft({}); setKey("");setConnected(null);connecting.reset(); remoteConnection.reload();
  });
  return <details className="block remote-local-settings" open={Boolean(saved.data?.configured)}><summary>로컬에서 쓸 때 · 원격 실험실</summary><section aria-labelledby="remote-lab-title">
    <h2 id="remote-lab-title">원격 실험실</h2>
    <p className="note">로컬에서 만든 결과와 벡터를 팀 실험실에 올려요. PDF 원본은 보내지 않아요. 저장한 키는 이 서버가 업로드할 때만 사용해요.</p>
    <form className="form-stack" onSubmit={event => { event.preventDefault(); save(); }}>
      <Field label="원격 주소"><TextInput id="remote-url" type="url" value={value("url")} required maxLength={1000} placeholder="https://lab.example.com"
        onChange={e => setDraft(d => ({ ...d, url: e.target.value }))} /></Field>
      <Field label="장비 이름"><TextInput value={value("device")} required maxLength={120} placeholder="민수의 노트북"
        onChange={e => setDraft(d => ({ ...d, device: e.target.value }))} /></Field>
      <Field label="원격 개인 API 키"><TextInput type="password" autoComplete="off" value={key} required maxLength={512} placeholder="rlab_…"
        onChange={e => setKey(e.target.value)} /></Field>
      <p className="note remote-key-guide"><a href={guide || '#remote-url'} target={guide?'_blank':undefined} rel="noopener noreferrer">원격 실험실에서 개인 키 발급하기</a> · 원격 설정의 ‘다른 실험실에서 쓸 개인 API 키’에서 발급해요.</p>
      <p className="note remote-key-note">{saved.data?.configured?'저장된 키가 있어요. 바꿀 때는 새 키를 입력해 주세요.':'원격 주소를 입력하면 위 링크로 키 발급 화면을 열 수 있어요.'}</p>
      <div className="actions"><Button type="submit" busy={saving.busy} disabled={connecting.busy}>연결 저장</Button>
        <Button disabled={!saved.data?.configured || modified || saving.busy} busy={connecting.busy} onClick={connect}>연결 확인</Button>
        <Button disabled={!saved.data?.configured || connecting.busy} busy={removing.busy} onClick={remove}>연결 지우기</Button></div>
    </form>
    <div className="remote-connection-state" role="status">{modified?'주소·키를 바꿨으면 연결 저장을 먼저 눌러 주세요.':connecting.busy?'원격의 키 주인과 만료일을 확인하고 있어요.':connecting.error?<Status error={connecting.error}/>:connected?.remote_url===saved.data?.url && saved.data?.configured?`연결됐어요 · 키 주인 ${connected.nickname} · 만료 ${dateLabel(connected.expires_at)}`:'연결 확인을 누르면 원격 주소와 저장된 키를 검사해요.'}</div>
    <Status loading={saved.loading} error={saved.error || saving.error || removing.error}>{saving.result}</Status>
  </section></details>;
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
  const alreadyPresent=check.data?.ok && check.data.create?.length===0;
  return <Modal open id="remote-upload" onClose={close} title="원격에 올리기">
    <p>필요한 파싱·청킹·벡터와 실험 기록을 함께 올려요.</p>
    {check.loading ? <p className="remote-busy" role="status">묶음을 만들고 원격과 비교하고 있어요. 벡터가 많으면 10~30초 걸려요.</p>
      : <Status error={check.error}>{check.data?.message}</Status>}
    {check.data?.problems?.map(p => <p className="notice" key={p}>{p}</p>)}
    {check.data?.warnings?.map(p => <p className="note" key={p}>{p}</p>)}
    {check.error && <p><a href={href("settings")}>설정에서 원격 주소와 키 확인하기</a></p>}
    {alreadyPresent && <p className="notice">이미 원격에 모두 있어요 · <a href={check.data.result_link} target="_blank" rel="noopener noreferrer">원격에서 보기</a></p>}
    {!pushId && <div className="actions"><Button className="btn btn-primary" disabled={!check.data?.ok || alreadyPresent} busy={uploading.busy} onClick={upload}>확인하고 올리기</Button>
      <Button onClick={check.reload} disabled={uploading.busy}>다시 점검</Button></div>}
    {uploading.busy ? <p className="remote-busy" role="status">벡터를 포함한 묶음을 보내고 있어요.</p>
      : <Status error={uploading.error || progress.error}>{job?.error || progress.data?.error || measure?.message}</Status>}
    {measure?.total > 0 && <progress aria-label="원격 가져오기 진행" max={measure.total} value={measure.completed || 0} />}
    {job && <p role="status">{job.status === "done" ? "원격에 올렸어요. 점수는 ‘로컬 점수’로 표시돼요." : job.status === "failed" ? "가져오기가 멈췄어요. 위 원인을 확인해 주세요." : "원격 작업 큐에서 가져오고 있어요."}</p>}
    {progress.error && <Button onClick={progress.reload}>진행 상태 다시 확인</Button>}
    {progress.data?.result_link && <a className="btn btn-primary" href={progress.data.result_link} target="_blank" rel="noopener noreferrer">원격 결과 열기</a>}
    {progress.data?.link && <a className="btn" href={progress.data.link} target="_blank" rel="noopener noreferrer">원격 작업과 결과 열기</a>}
  </Modal>;
}

export function ImportBadge({ source }) {
  if (!source) return null;
  return <p className="import-badge small" role="note" aria-label="가져온 결과의 출처">로컬에서 가져옴 · 장비 {source.device} · 올린 사람 {creatorLabel(source.uploader)}
    {source.score_origin === "local" && <strong> · 로컬 점수</strong>}</p>;
}

export function RemoteResultTools({ kind, recordId, recordKind, score = false,provenance,showBadge=true }) {
  const [open, setOpen] = useState(false);
  const connection=remoteConnection.use();
  const exportKind = recordKind === "index" ? "index" : recordKind === "work" ? "output" : recordKind === "archive" && kind === "parsing" ? "artifact" : recordKind==='archive' && kind==='search'?'run':kind;
  const source = useAsync(signal => api("/remote-sync/provenance", { signal, query: { kind, record_id: recordId } }), [kind, recordId],{enabled:provenance===undefined && (score || showBadge)});
  const origin=provenance===undefined?source.data:provenance;
  const [rescore, rescoring] = useAction(async () => {
    const result = await api(`/remote-sync/rescore/${encodeURIComponent(recordId)}`, { method: "POST", sendKey: true });
    watchJob(result.job_id); return result;
  });
  return <div className="remote-result-tools" onClick={e => e.stopPropagation()}>
    {showBadge && <ImportBadge source={origin} />}
    <div className="actions">{connection.data?.configured && <Button className="btn btn-quiet btn-sm" onClick={() => setOpen(true)}>원격에 올리기</Button>}
      {score && origin && <Button className="btn btn-quiet btn-sm" busy={rescoring.busy} onClick={rescore}>원격에서 다시 채점</Button>}</div>
    {rescoring.error && <Status error={rescoring.error} />}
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
