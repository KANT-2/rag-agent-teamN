import {PersonalOpenAIUsage} from '../components/PersonalOpenAI.jsx';
import {savedPersonalKeyHeaders} from '../lib/personal-openai.js';
import {VerificationEvidence} from '../components/AnalysisReports.jsx';
import {SettingsInspector} from '../components/SettingsInspector.jsx';
import { useEffect, useRef, useState } from "react";
import { useToast } from "../components/feedback.jsx";
import { MetricLabel } from "../components/MetricLabel.jsx";
import { Modal } from "../components/Modal.jsx";
import { Field, TextArea } from "../components/form.jsx";
import { Button, LoadState, ScreenTitle, Tag } from "../components/ui.jsx";
import { Documents, Chunks, Questions, Stages, Reports, Vectors, WorkResults } from "../components/RecordEvidence.jsx";
import { DocumentText, fieldLabel, formatValue, PipelineView, StructuredData } from "../components/ResultData.jsx";
import { api, session, useSession } from "../lib/api.js";
import { creatorLabel, pusherLabel, fmtTime, sizeLabel } from "../lib/format.js";
import { useAsync } from "../lib/hooks.js";
import { useJobs } from "../lib/jobs.js";
import { METRICS, fmtMetric, recordHref, shortSha } from "../lib/records.js";
import { href, setRouteParams, useRoute, useScreenParams } from "../lib/router.js";

const METRIC_NAMES = {"hit@5":"상위 5개 검색 적중률","mrr@10":"첫 정답의 검색 순위 · MRR","recall@10":"상위 10개 근거 재현율","context_evidence_complete_rate":"최종 근거 충족률","citation_valid_rate":"인용 유효율","latency_p50_ms":"응답 시간 중앙값"};
const stateLabel = value => ({shared:"재현 전",reproducing:"재현 중",reproduced:"재현 확인",diverged:"결과 차이 있음",failed:"재현 실패",reproduction:"재현 실행"}[value]||value);
function MetricCards({metrics={}}) {
 const known=METRICS.filter(m=>metrics[m.key]!=null).slice(0,6);
 const values=known.length?known.map(m=>({key:m.key,label:METRIC_NAMES[m.key]||m.label,value:metrics[m.key]})):
  Object.entries(metrics).filter(([k,v])=>typeof v==='number' && !/cache|tokens|cost|version/.test(k)).slice(0,6).map(([key,value])=>({key,label:fieldLabel(key),value}));
 if(!values.length)return null;
 return <div className="metric-grid">{values.map(m=><article key={m.key}><MetricLabel metric={m.key} label={METRICS.find(x=>x.key===m.key)?.label || m.label}/><strong>{/hit@|recall@|_rate$/.test(m.key)?`${(m.value*100).toFixed(1)}%`:fmtMetric(m.key,m.value)}</strong>{/hit@|recall@|_rate$/.test(m.key)&&<div className="metric-meter"><i style={{width:`${Math.max(0,Math.min(100,m.value*100))}%`}}/></div>}</article>)}</div>;
}

function Notes({notes}) {
 const [open,setOpen]=useState(false);
 if(!notes?.length)return null;
 const first=notes[0],content=first.content;
 const observation=typeof content==='object'?(content.observed_result||content.conclusion||content.decision_rationale||''):typeof content==='string'?content:first.text||'';
 return <><section className="panel note-preview"><div><h2>관찰과 판단</h2>{observation&&<p>{String(observation).slice(0,180)}{String(observation).length>180?'…':''}</p>}</div><Button onClick={()=>setOpen(true)}>기록 읽기</Button></section>
 <Modal id="experiment-notes" open={open} title="관찰과 판단" onClose={()=>setOpen(false)}>{notes.map((note,i)=><div className="experiment-note" key={i}>{note.content?<StructuredData data={note.content}/>:<DocumentText text={note.text}/>}</div>)}</Modal></>;
}

function Overview({record,info,onTab}) {
 const m=record.manifest;
 return <div className="evidence-stack"><MetricCards metrics={record.metrics}/>
  <div className="overview-layout"><section className="panel"><div className="panel-heading"><h2>실험 요약</h2><span className="subtle-badge">{info.category_label}</span></div>
    {info.description?<div className="research-question"><span className="eyebrow">실험 가설</span><DocumentText text={info.description}/></div>:info.question?<div className="research-question"><span className="eyebrow">실험 질문</span><h3>{info.question}</h3></div>:<p className="muted">저장된 결과와 처리 과정을 아래에서 확인할 수 있습니다.</p>}
    {m.conclusion && <div className="research-conclusion"><span className="eyebrow">결론</span><DocumentText text={m.conclusion}/></div>}
    <div className="result-shortcuts">{[["documents","파싱 본문","사용한 설정과 페이지별 본문"],["chunks","청킹 결과","청킹 설정과 실제 청크"],["questions","문항별 결과","질문·답변과 검색 근거"],["reports","분석 자료","실험 비교표와 분석 결과"]].filter(([key])=>info.views.some(v=>v.key===key)).map(([key,title,note])=><button type="button" key={key} onClick={()=>onTab(key)}><strong>{title}</strong><span>{note}</span><small>{info.views.find(v=>v.key===key)?.count?.toLocaleString('ko') || '결과'} 보기</small></button>)}</div>
  </section><aside className="panel experiment-facts"><h2>실행 정보</h2><dl className="property-list">
   {info.counts.map(c=><div key={c.label}><dt>{c.label}</dt><dd>{c.value.toLocaleString('ko')}개</dd></div>)}
   {record.dataset_name && <div><dt>데이터셋</dt><dd>{record.dataset_name}</dd></div>}
   {m.kind==='evaluation' && <><div><dt>답변 생성</dt><dd>{m.generate?'포함':'검색 평가만 실행'}</dd></div><div><dt>반복</dt><dd>{m.repeats}회</dd></div></>}
   <div><dt>실행 시각</dt><dd>{fmtTime(record.created_at)}</dd></div><div><dt>푸시한 사람</dt><dd>{pusherLabel(record)}</dd></div><div><dt>커밋 작성자</dt><dd>{creatorLabel(record.owner)}</dd></div>
   {m.kind==='evaluation' && <div><dt>재현 상태</dt><dd>{stateLabel(record.reproduction)}</dd></div>}
  </dl>{info.submission && <div className="submission-history-summary"><h3>당시 제출 정보</h3><StructuredData data={info.submission}/></div>}</aside></div>
  <Notes notes={info.notes}/>
  {record.parent && <section className="panel lineage-panel"><div><span className="eyebrow">기준 실험</span><a href={recordHref(record.parent)}>이 실험의 비교 기준 확인</a></div><a className="btn" href={href('compare',{a:record.parent,b:record.record_id})}>기준과 결과 비교</a></section>}
 </div>;
}

function Reproduction({record,info,onChange,onReproduce,requesting,returnTo}) {
 const [reason,setReason]=useState(''),[busy,setBusy]=useState(false),[modal,setModal]=useState('');
 const pinPending=useRef(false),pinTrigger=useRef(null),restorePinFocus=useRef(false);
 useEffect(()=>{if(!busy&&restorePinFocus.current){restorePinFocus.current=false;if(document.activeElement===document.body)pinTrigger.current?.focus({preventScroll:true});}},[busy]);
 const toast=useToast(),sess=useSession(),m=record.manifest,proof=info.committed_verification;
 const plan=useAsync(signal=>api(`/replays/${record.record_id}/reproduction-plan`,{signal}),[record.record_id]);
 const requiresOpenAI=typeof plan.data?.requires_openai==='boolean'?plan.data.requires_openai:null;
 const keyMissing=requiresOpenAI===true&&!Boolean(sess.google_user&&sess.personal_openai);
 const pin=async()=>{if(pinPending.current)return;pinPending.current=true;restorePinFocus.current=document.activeElement===pinTrigger.current;setBusy(true);try{const result=await api(`/replays/${record.record_id}/pin`,{method:record.pinned_at?'DELETE':'POST',body:record.pinned_at?undefined:{reason}});onChange(result);toast(record.pinned_at?'후보 고정을 해제했습니다.':'제출 후보로 고정했습니다. 제출 설정에서 준비 상태를 확인하세요.');}catch(e){toast(e.message,true);}finally{pinPending.current=false;setBusy(false);}};
 const latest=record.reproductions?.[0],verified=record.reproduction==='reproduced',refs=m.source?.replay?.files||{};
 return <div className="evidence-v3 reproduction-workspace">{m.kind==='evaluation'&&<div className="reproduction-primary-grid"><section className="panel"><div className="panel-heading"><div><span className="eyebrow">1 · 같은 조건으로 확인</span><h2>서버 재현</h2></div><Tag className={verified?'tag-ok':''}>{stateLabel(record.reproduction)}</Tag></div><p>저장한 문서·청크·벡터와 질문셋으로 다시 실행하고 결과를 비교합니다.</p><dl className="stage-facts"><div><dt>질문</dt><dd>{m.dataset?.cases?.toLocaleString('ko')||'—'}문항</dd></div><div><dt>답변 생성</dt><dd>{m.generate?'포함':'생략 · 검색 평가'}</dd></div><div><dt>기록 코드</dt><dd><code title={m.code?.commit}>{shortSha(m.code?.commit)}</code></dd></div><div><dt>서버 코드</dt><dd><code title={plan.data?.server_commit}>{shortSha(plan.data?.server_commit)}</code></dd></div></dl>
 <LoadState loading={plan.loading} error={plan.error} retry={plan.reload}>실행 조건을 확인하는 중입니다.</LoadState>{plan.data?.issue&&<p className="readiness-note"><strong>실행 조건 확인 필요</strong><span>{plan.data.issue.code==='code'?'기록한 코드와 현재 서버 코드가 다릅니다. 기록의 코드 버전을 서버에 배포한 뒤 재현할 수 있습니다.':plan.data.issue.message}</span></p>}
 {latest&&<div className="latest-reproduction"><strong>{stateLabel(latest.status)}</strong><span>{fmtTime(latest.requested_at)}</span>{latest.error&&<p>{latest.error}</p>}{latest.result_record_id&&<a href={href('compare',{a:record.record_id,b:latest.result_record_id})}>재현 결과 비교 →</a>}</div>}
 <PersonalOpenAIUsage required={requiresOpenAI} returnTo={returnTo}/>
 <Button className="btn btn-primary" busy={requesting||record.reproduction==='reproducing'} disabled={!plan.data?.ready||keyMissing} onClick={()=>onReproduce(requiresOpenAI)}>{record.reproduction==='reproducing'?'재현 실행 중':'서버 재현 시작'}</Button></section>
 <section className="panel"><div className="panel-heading"><div><span className="eyebrow">2 · 사람이 제출 후보 확정</span><h2>제출 후보</h2></div>{record.pinned_at&&<Tag className="tag-ok">고정됨</Tag>}</div><p>이 실험을 후보로 고정한 다음 제출 설정에서 사용할 결과를 확정합니다.</p>{!record.pinned_at&&!verified&&<Field label="재현 전 고정 사유" note="서버 재현 전에는 커밋된 대조 자료 등 직접 확인한 근거를 남겨 주세요."><TextArea value={reason} onChange={e=>setReason(e.target.value)} placeholder="확인한 결과와 고정하려는 이유"/></Field>}<div className="actions"><Button ref={pinTrigger} className="btn btn-primary" busy={busy} disabled={!record.pinned_at&&!verified&&!reason.trim()} onClick={pin}>{record.pinned_at?'후보 고정 해제':'제출 후보로 고정'}</Button>{record.pinned_at&&<a className="btn" href={href('submission',{record:record.record_id})}>제출 설정으로 이동 →</a>}</div><p className="proof-caption">제출에 사용한 벡터 캐시는 평가가 끝난 뒤에도 유지합니다.</p></section></div>}
 {proof&&<section className="panel committed-proof-summary"><div><span className="eyebrow">기록에 포함된 대조 자료</span><h2>커밋 기반 검증</h2><p>{proof.questions?.toLocaleString('ko')}문항 · {proof.chunks?.toLocaleString('ko')}청크 · {proof.checks?.length}개 항목을 대조한 자료가 있습니다.</p></div><Button onClick={()=>setModal('proof')}>대조 내용 보기</Button></section>}
 <div className="reproduction-resources"><button type="button" onClick={()=>setModal('settings')}><strong>실행 설정·프롬프트</strong><span>단계별 조건을 읽습니다.</span></button><button type="button" onClick={()=>setModal('files')}><strong>공유한 산출물</strong><span>내용 ID와 원본 파일을 확인합니다.</span></button></div>
 <Modal id="reproduction-proof" open={modal==='proof'} title="커밋에 포함된 재현 대조" onClose={()=>setModal('')}><VerificationEvidence proof={proof||{}} id={record.record_id}/></Modal><Modal id="pipeline-settings" open={modal==='settings'} title="실행 설정과 프롬프트" onClose={()=>setModal('')}><SettingsInspector config={info.config}/></Modal><Modal id="replay-assets" open={modal==='files'} title="공유한 산출물" onClose={()=>setModal('')}><div className="shared-asset-list">{Object.entries(refs).map(([path,ref])=><a key={path} href={`/api/replays/${record.record_id}/assets/${ref.kind}/${ref.id}.${ref.ext}`} download><div><strong>{path.split('/').at(-1)}</strong><span>experiment-data/{ref.kind}/</span><code>{ref.id.slice(0,16)}…</code></div><span>{sizeLabel(ref.bytes)} ↓</span></a>)}</div></Modal></div>;
}

export function RecordDetail({id,active,onBack,picking=false,returnRecord=''}) {
 const params=useScreenParams(active),{finished}=useJobs(),toast=useToast();
 const tabsRef=useRef(null),pageRef=useRef(null);
 const detail=useAsync(signal=>api(`/replays/${id}`,{signal}),[id,finished],{enabled:active});
 const model=useAsync(signal=>api(`/replays/${id}/view`,{signal}),[id],{enabled:active,keep:false});
 const record=detail.data,info=model.data;
 const [requesting,setRequesting]=useState(false);
 useEffect(()=>{if(active&&record){const title=pageRef.current?.querySelector('h1');title?.focus({preventScroll:true});window.scrollTo({top:0});}},[id,active,Boolean(record)]);
 useEffect(()=>{const nav=tabsRef.current,target=nav?.querySelector('[aria-current="page"]');if(nav&&target)nav.scrollTo({left:target.offsetLeft-(nav.clientWidth-target.offsetWidth)/2});},[id,params.get('tab'),info]);
 const reproduce=async requiresOpenAI=>{setRequesting(true);try{await api(`/replays/${id}/reproduce`,{method:'POST',body:{},headers:requiresOpenAI===false?undefined:savedPersonalKeyHeaders()});detail.reload();toast('서버에 재현을 요청했습니다.');}catch(e){if(e.status===422)api('/session',{fresh:true}).then(current=>session.set(prior=>({...prior,...current,loaded:true}))).catch(()=>{});toast(e.message,true);}finally{setRequesting(false);}};
 if(!record||!info)return <section className="view-section lab-page"><header className="page-head"><div><ScreenTitle>{record?.title||'실험 결과'}</ScreenTitle></div><Button onClick={onBack}>목록</Button></header><LoadState loading={detail.loading||model.loading} error={detail.error||model.error} retry={()=>{detail.reload();model.reload();}}>실험 결과를 불러오는 중입니다.</LoadState></section>;
 const m=record.manifest;
 const available=new Set(info.views.map(v=>v.key));
 const tabs=[['overview','결과 요약'],['documents','파싱'],['chunks','청킹'],['vectors','임베딩'],['questions','문항·검색 결과'],['stages','단계별 입출력'],['work','작업 결과'],['reports','분석 자료'],['reproduction',m.kind==='evaluation'?'재현·제출':'설정·파일']].filter(([key])=>['overview','reproduction'].includes(key)||available.has(key));
 const requested={config:available.has('documents')?'documents':'reproduction',code:'reproduction'}[params.get('tab')]||params.get('tab')||'overview';
 const tab=tabs.some(([key])=>key===requested)?requested:'overview';
 const onTab=key=>setRouteParams({tab:key==='overview'?null:key});
 const canReproduce=m.kind==='evaluation'&&m.files['config.yaml']&&m.files['dataset.jsonl']&&m.code?.commit&&!record.reproduction_of;
 return <section ref={pageRef} id="view-records" className="view-section lab-page detail-page">
  <div className="detail-back-row"><button type="button" className="back-to-results" onClick={onBack}><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="m14 5-7 7 7 7"/></svg>실험 목록</button></div>
  {picking&&<aside className="candidate-review-banner" aria-label="제출 후보 검토"><div><strong>{m.kind!=='evaluation'?'평가 실험을 선택해 주세요.':record.pinned_at?'제출 후보로 고정된 실험입니다.':'이 실험을 제출 후보로 검토하고 있습니다.'}</strong><p>{m.kind!=='evaluation'?'분석 자료는 제출 후보로 고정할 수 없습니다. 실험 목록에서 평가 실험을 찾아 주세요.':record.pinned_at?'제출 설정으로 돌아가 이 기록의 준비 상태를 확인하세요.':'결과와 재현 상태를 확인한 뒤 직접 후보로 고정하세요. 고정만으로 제출되지는 않습니다.'}</p></div><div className="actions">{m.kind==='evaluation'&&(record.pinned_at?<a className="btn btn-primary" href={href('submission',{record:id,step:2})}>이 후보로 제출 준비</a>:tab!=='reproduction'&&<Button onClick={()=>onTab('reproduction')}>재현·고정 조건 확인</Button>)}<a className="btn" href={href('submission',{record:returnRecord,step:2})}>선택 취소</a></div></aside>}
  <header className="page-head"><div><div className="title-tags"><span className="subtle-badge">{info.category_label}</span>{m.kind==='evaluation'&&<Tag className={record.reproduction==='reproduced'?'tag-ok':''}>{stateLabel(record.reproduction)}</Tag>}{record.pinned_at&&<Tag className="tag-ok">제출 후보</Tag>}</div><ScreenTitle className="experiment-title" aria-label={record.title}>{record.title.split(/\s+·\s+/).map((part,i)=><span className="title-unit" key={i}>{part}</span>)}</ScreenTitle><p>Git 작성자 {creatorLabel(record.owner)} · {fmtTime(record.created_at)}{m.dataset?.cases?` · ${m.dataset.cases}문항`:''}</p></div><div className="actions">{record.parent&&<a className="btn" href={href('compare',{a:record.parent,b:id})}>기준과 비교</a>}{canReproduce&&tab!=='reproduction'&&<Button className="btn btn-primary" onClick={()=>onTab('reproduction')}>재현·제출</Button>}</div></header>
  <nav ref={tabsRef} className="result-tabs" aria-label="실험 결과 보기">{tabs.map(([key,label])=><button type="button" key={key} aria-current={tab===key?'page':undefined} onClick={()=>onTab(key)}>{label}</button>)}</nav>
  <div className="result-tab-panel" key={`${id}-${tab}`}>
   {tab==='overview'&&<Overview record={record} info={info} onTab={onTab}/>}
   {tab==='documents'&&<Documents id={id} info={info}/>}
   {tab==='chunks'&&<Chunks id={id} info={info} initialQuery={params.get('q')||''}/>}
   {tab==='vectors'&&<Vectors id={id} files={m.files} info={info}/>}
   {tab==='questions'&&<Questions id={id} generated={m.generate} initialQuery={params.get('q')||''}/>}
   {tab==='stages'&&<Stages id={id} info={info} initialQuery={params.get('q')||''}/>}
   {tab==='reports'&&<Reports id={id} info={info}/>}
   {tab==='work'&&<WorkResults id={id}/>}
   {tab==='reproduction'&&<Reproduction record={record} info={info} returnTo={href('records',{id,tab:'reproduction',purpose:picking?'submission':null,return_record:picking?returnRecord:null})} onChange={result=>{if(result)detail.set(current=>({...current,...result}));detail.reload();}} onReproduce={reproduce} requesting={requesting}/>}
  </div>
 </section>;
}
