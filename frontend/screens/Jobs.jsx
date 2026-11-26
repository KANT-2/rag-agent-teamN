import { Checkbox } from '../components/form.jsx';
import { ImportedResults } from "../components/remote-sync/RemoteSync.jsx";
import { MiniJourney, journeyPosition } from '../components/MiniJourney.jsx';
import { useState } from 'react';
import { Button, LoadState, ScreenTitle, Status, Track } from '../components/ui.jsx';
import { FriendlyError } from '../components/FriendlyError.jsx';
import { api, useSession } from '../lib/api.js';
import { creatorLabel, fmtTime } from '../lib/format.js';
import { useAction, useAsync, usePoll } from '../lib/hooks.js';
import { isJobActive, jobProgress, pollJobs, useJobs, watchJob } from '../lib/jobs.js';
import { plain } from '../lib/glossary.js';
import { href, useScreenParams, setRouteParams } from '../lib/router.js';

const STATES = { '':'전체 상태', running:'진행 중', queued:'기다리는 중', failed:'멈춤', done:'끝남', cancelled:'취소됨' };
const KINDS = { '':'모든 종류', pdf:'문서 읽기', chunking:'조각 나누기', embedding:'색인 만들기', experiments:'비교 실험', submission:'공식 제출 배치', imports:'원격 가져오기' };
const kindOf = job => job.kind === 'remote_import' ? 'imports' : job.kind === 'run_experiment' ? 'experiments' : job.kind === 'build_submission_index' ? 'submission' : job.station?.key || 'embedding';
const target = job => job.kind === 'remote_import' ? href('jobs',{job:job.job_id}) : job.result?.index_version ? href('embedding',{kind:'index',version:job.result.index_version}) : job.result?.experiment_id ? href('experiments',{exp:job.result.experiment_id}) : job.work_id ? href('rag-work',{work:job.work_id,stage:job.stage}) : href(kindOf(job)==='submission'?'submission':kindOf(job));

function JobCard({ job, selected, choose, reload, mine }) {
  const progress = jobProgress(job.progress);
  const work=useAsync(signal=>api(`/rag-work/${encodeURIComponent(job.work_id)}`,{signal}),[job.work_id,job.status],{enabled:Boolean(selected && mine && job.work_id)});
  const [acknowledge,acknowledging]=useAction(async()=>{await api(`/jobs/${encodeURIComponent(job.job_id)}/acknowledge`,{method:'POST'});reload();pollJobs();});
  const [cancel, cancelling] = useAction(async () => {
    await api(`/rag-work/${encodeURIComponent(job.work_id)}/jobs/${encodeURIComponent(job.job_id)}/cancel`, {method:'POST'});
    reload(); pollJobs();
  });
  const [retry, retrying] = useAction(async () => {
    const base=`/rag-work/${encodeURIComponent(job.work_id)}/steps/${encodeURIComponent(job.stage)}`;
    const settings=await api(`${base}/config`);
    const result=await api(`${base}/start`,{method:'POST',sendKey:true,body:{revision:settings.revision,config:settings.config,...job.retry}});
    watchJob(result.job_id);reload();
  });
  const kind=kindOf(job), name=job.station?.name || KINDS[kind] || plain(job.stage);
  const elapsed=(Date.parse(job.updated_at)-Date.parse(job.started_at))/1000;
  const remaining=job.status==='running' && progress?.done>0 && elapsed>0 ? Math.ceil(elapsed/progress.done*(progress.total-progress.done)) : null;
  const line=kind==='experiments'?'line-compare':['pdf','chunking','embedding'].includes(job.station?.key || kind)?'line-prep':'line-question';
  return <li className={`job-row job-card ${line}`}>
    <button className="card-open" aria-expanded={selected} onClick={choose}><span className="station-symbol" aria-hidden="true"/><strong>{name}</strong><span className="job-state" data-state={job.status} role="status">{STATES[job.status] || '준비 중'}</span></button>
    <p className="small faint">{creatorLabel(job)} · 시작 {fmtTime(job.started_at || job.created_at)}</p>
    <div className="job-progress"><Track pct={job.status==='done'?100:progress?progress.done/progress.total*100:0}/><p>{progress?`${progress.done}/${progress.total} · `:''}{remaining!=null?`약 ${remaining}초 남았어요`:job.status==='running'?'끝나는 시간을 계산하고 있어요.':job.status==='failed'?'아래 원인을 해결한 뒤 다시 출발해요.':job.status==='done'?'결과를 다음 역에서 이어 쓸 수 있어요.':'차례가 오면 자동으로 출발해요.'}</p></div>
    <div className="job-message">{job.status==='failed'?<FriendlyError error={job.error} actionClassName="btn btn-primary"/>:<p>{job.status==='done'?'만든 결과를 열어 다음 역으로 가세요.':job.status==='queued'?'다른 작업이 끝나면 자동으로 시작해요.':'역을 누르면 진행 기록을 자세히 볼 수 있어요.'}</p>}</div>
    <div className="actions">{mine && job.status==='failed' && !job.acknowledged && <Button busy={acknowledging.busy} onClick={acknowledge}>확인했어요</Button>}<a className="btn btn-quiet btn-sm" href={target(job)}>{job.status==='failed'?'다시 실행할 단계 열기':'결과와 단계 보기'}</a>
      {mine && job.kind==='work_step' && job.stage && job.status==='failed' && <Button className="btn btn-sm" busy={retrying.busy} onClick={retry}>다시 실행</Button>}
      {mine && job.kind==='work_step' && isJobActive(job) && <Button className="btn btn-quiet btn-sm" busy={cancelling.busy} disabled={Boolean(job.cancel_requested)} onClick={cancel}>{job.cancel_requested?'취소하고 있어요':'작업 취소'}</Button>}
    </div>{(acknowledging.error || cancelling.error || retrying.error) && <Status error={acknowledging.error || cancelling.error || retrying.error}/>}
    {selected && <section className="job-detail"><h3>지나온 단계와 로그 요약</h3>{work.data && <><MiniJourney current={journeyPosition(work.data)}/><p>끝난 역: {work.data.completed.map(plain).join(' → ') || '아직 출발 전이에요'}</p></>}<p>{name}역 · {job.progress?.message || '자세한 진행 기록이 없어요.'}</p>
      <p>접수 {fmtTime(job.created_at)} → {job.started_at?'출발 '+fmtTime(job.started_at):'출발 대기'}{job.finished_at?' → 도착 '+fmtTime(job.finished_at):''}</p>
      <a href={target(job)}>만든 결과물과 설정 열기 →</a>
      {job.kind === "remote_import" && <ImportedResults items={job.result?.items} />}
      <details><summary>기술 정보</summary><pre className="code-box">{JSON.stringify({job_id:job.job_id,result:job.result,error:job.error},null,2)}</pre></details>
    </section>}
  </li>;
}

export function Jobs({ active }) {
  const sess=useSession(), { finished }=useJobs(), params=useScreenParams(active);
  const [showAcknowledged,setShowAcknowledged]=useState(false);
  const [mine,setMine]=useState(false),[status,setStatus]=useState(''),[kind,setKind]=useState(''),[limit,setLimit]=useState(50);
  const request=useAsync(signal=>api('/jobs',{signal,query:{limit:500,include_personal:true}}),[finished],{enabled:active});
  usePoll(request,active,5000);
  const summary=useAsync(signal=>api('/jobs/summary',{signal}),[finished],{enabled:active});
  usePoll(summary,active,5000);
  const all=request.data || [], account=sess.google_user?.email || sess.profile?.account || 'local';
  const rows=all.filter(job=>(showAcknowledged || !job.acknowledged) && (!mine || job.owner===account) && (!status || job.status===status) && (!kind || kindOf(job)===kind));
  const today=new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Seoul'});
  return <section id="view-jobs" className="view-section line-prep">
    <header className="page-head"><div><ScreenTitle>{plain("jobs")}</ScreenTitle><p>문서와 질문이 어느 역을 지나고 있는지 봐요. 멈춘 작업은 여기서 다시 출발해요.</p></div><Button className="btn btn-primary" onClick={()=>{request.reload();pollJobs();}}>상태 새로고침</Button></header>
    <div className="job-summary" aria-label="작업 요약">{[['running','진행 중'],['queued','기다리는 중'],['failed','멈춤'],['done','오늘 끝남']].map(([state,label])=><div key={state}><strong>{summary.data?.[state==='done'?'today_done':state] ?? all.filter(job=>job.status===state && (state!=='done' || new Date(job.finished_at).toLocaleDateString('en-CA',{timeZone:'Asia/Seoul'})===today)).length}</strong><span>{label}</span></div>)}</div>
    <div className="job-filters"><div className="chip-filters" aria-label="작업 필터"><div role="group" aria-label="작업자">{[[false,'전체'],[true,'내 작업']].map(([value,label])=><Button key={label} aria-pressed={mine===value} onClick={()=>setMine(value)}>{label}</Button>)}</div>
      <div role="group" aria-label="상태">{Object.entries(STATES).map(([value,label])=><Button key={value} aria-pressed={status===value} onClick={()=>setStatus(value)}>{label}</Button>)}</div>
      <div role="group" aria-label="종류">{Object.entries(KINDS).map(([value,label])=><Button key={value} aria-pressed={kind===value} onClick={()=>setKind(value)}>{label}</Button>)}</div></div><Checkbox checked={showAcknowledged} onChange={e=>setShowAcknowledged(e.target.checked)}>확인한 작업도 보기</Checkbox></div>
    <LoadState loading={request.loading && !request.data} error={request.error} retry={request.reload}>작업 카드를 불러오고 있어요.</LoadState>
    <p className="list-count small faint">최근 작업 {rows.length}개{all.length===500?' · 최근 500개에서 찾아요':''}</p>
    <ul className="job-cards job-list" aria-label="작업 목록">{rows.slice(0,limit).map(job=><JobCard key={job.job_id} job={job} mine={job.owner===account} selected={params.get('job')===job.job_id} choose={()=>setRouteParams({job:params.get('job')===job.job_id?null:job.job_id})} reload={request.reload}/>)}</ul>
    {rows.length>limit && <Button onClick={()=>setLimit(limit+50)}>작업 더 보기</Button>}
    {request.data && !rows.length && <section className="empty-journey"><h2>출발할 작업이 없어요</h2><p>작은 매뉴얼로 시작하면 문서 읽기부터 답 쓰기까지 여기에 진행 상황이 생겨요.</p><a className="btn btn-primary" href={href('rag-work')}>첫 작업 시작하기</a></section>}
  </section>;
}
