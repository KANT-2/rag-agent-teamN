import { Fragment, useState } from 'react';
import { Field, Select, TextInput } from '../components/form.jsx';
import { Button, LoadState, ScreenTitle, Status, Track } from '../components/ui.jsx';
import { api, useSession } from '../lib/api.js';
import { creatorLabel, fmtTime } from '../lib/format.js';
import { useAction, useAsync, usePoll } from '../lib/hooks.js';
import { isJobActive, jobProgress, pollJobs, useJobs } from '../lib/jobs.js';
import { JOB_KIND_LABELS } from '../lib/labels.js';
import { recordHref } from '../lib/records.js';
import { useScreenParams, setRouteParams } from '../lib/router.js';

const STATES={running:'실행 중',queued:'대기',failed:'실패',done:'완료',cancelled:'취소'};
const kind=job=>JOB_KIND_LABELS[job.kind] || '이전 작업';
function JobDetails({job,mine,reload}) {
  const [acknowledge,state]=useAction(async()=>{
    await api(`/jobs/${job.job_id}/acknowledge`,{method:'POST'});
    reload();pollJobs();
  });
  return <div className="job-detail-content"><div className="facts"><div><dt>작업 ID</dt><dd><code>{job.job_id}</code></dd></div><div><dt>종료 신호</dt><dd>{job.execution?.exit_signal || '기록 없음'}</dd></div></div>
    {job.error && <p className="notice error">{job.error}</p>}<p className="small faint">{job.execution?.last_stage || job.progress?.message}</p>
    <div className="actions">{mine && job.status==='failed' && !job.acknowledged && <Button busy={state.busy} onClick={()=>acknowledge()}>확인</Button>}{job.record_id && <a className="btn" href={recordHref(job.record_id)}>기록 보기</a>}</div><Status error={state.error}/>
  </div>;
}
export function Jobs({active}) {
  const session=useSession(),{finished}=useJobs(),params=useScreenParams(active);
  const [mine,setMine]=useState(false),[status,setStatus]=useState(''),[query,setQuery]=useState('');
  const data=useAsync(signal=>api('/jobs',{signal,query:{limit:500,include_personal:true}}),[finished],{enabled:active});
  usePoll(data,active,5000);
  const account=session.google_user?.email || session.profile?.account || 'local';
  const all=data.data || [],needle=query.trim().toLocaleLowerCase();
  const rows=all.filter(job=>(!mine || job.owner===account) && (!status || job.status===status) && (!needle || [creatorLabel(job),job.job_id,kind(job)].some(text=>text.toLocaleLowerCase().includes(needle))));
  return <section id="view-jobs" className="view-section lab-page"><header className="page-head"><div><ScreenTitle>팀 작업 큐</ScreenTitle><p>서버 실험·재현·제출 준비 상태를 확인합니다. 멈춘 작업은 작성자가 확인 처리할 수 있습니다.</p></div><Button onClick={data.reload}>새로고침</Button></header>
    <div className="job-summary">{['running','queued','failed','done'].map(key=><div key={key}><span>{STATES[key]}</span><strong>{all.filter(job=>job.status===key).length}</strong></div>)}</div>
    <section className="block"><div className="list-toolbar"><Field label="작업 검색" width="grow"><TextInput type="search" value={query} onChange={event=>setQuery(event.target.value)} placeholder="작성자, 작업 종류, ID"/></Field><Field label="상태"><Select value={status} onChange={event=>setStatus(event.target.value)}><option value="">전체 상태</option>{Object.entries(STATES).map(([key,label])=><option key={key} value={key}>{label}</option>)}</Select></Field><div className="segmented">{[[false,'팀 전체'],[true,'내 작업']].map(([value,label])=><button type="button" key={label} aria-pressed={mine===value} onClick={()=>setMine(value)}>{label}</button>)}</div></div>
      <LoadState loading={data.loading && !data.data} error={data.error} retry={data.reload}>작업 큐를 불러오는 중입니다.</LoadState>
      <div className="table-wrap"><table className="data-table queue-table"><thead><tr><th>작업</th><th>작성자</th><th>상태</th><th>현재 단계</th><th>시작 시각</th><th></th></tr></thead><tbody>{rows.map(job=>{
        const selected=params.get('job')===job.job_id,progress=jobProgress(job.progress);
        return <Fragment key={job.job_id}><tr><td><button className="table-link" aria-expanded={selected} onClick={()=>setRouteParams({job:selected?null:job.job_id})}>{kind(job)}</button></td><td>{creatorLabel(job)}</td><td><span className="job-state" data-state={job.status}>{STATES[job.status]}</span></td><td className="queue-progress">{isJobActive(job)?<><span>{job.progress?.message || '실행 대기'}</span>{progress && <Track pct={progress.done/progress.total*100}/>}</>:<span className="faint">{job.status==='failed'?'실패 원인 확인':STATES[job.status]}</span>}</td><td className="faint">{fmtTime(job.started_at || job.created_at)}</td><td><button className="link-btn" onClick={()=>setRouteParams({job:selected?null:job.job_id})}>{selected?'닫기':'상세'}</button></td></tr>{selected && <tr><td colSpan={6}><JobDetails job={job} mine={job.owner===account} reload={data.reload}/></td></tr>}</Fragment>;
      })}</tbody></table></div>{data.data && !rows.length && <p className="empty">조건에 맞는 작업이 없습니다.</p>}
    </section>
  </section>;
}
