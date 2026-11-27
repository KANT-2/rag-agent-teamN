import { useEffect, useRef, useState } from "react";
import { useToast } from "../components/feedback.jsx";
import { MetricLabel } from "../components/MetricLabel.jsx";
import { Modal } from "../components/Modal.jsx";
import { Field, TextArea } from "../components/form.jsx";
import { Button, LoadState, ScreenTitle, Tag } from "../components/ui.jsx";
import { Documents, Chunks, Questions, Stages, Reports, Vectors, WorkResults } from "../components/RecordEvidence.jsx";
import { DocumentText, fieldLabel, formatValue, PipelineView, StructuredData } from "../components/ResultData.jsx";
import { api } from "../lib/api.js";
import { creatorLabel, fmtTime, sizeLabel } from "../lib/format.js";
import { useAsync } from "../lib/hooks.js";
import { useJobs } from "../lib/jobs.js";
import { METRICS, fmtMetric, recordHref, shortSha } from "../lib/records.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";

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
   <div><dt>실행 시각</dt><dd>{fmtTime(record.created_at)}</dd></div><div><dt>공유자</dt><dd>{record.shared_by?creatorLabel(record.shared_by):'인증된 공유 정보 없음'}</dd></div><div><dt>커밋 작성자</dt><dd>{creatorLabel(record.owner)}</dd></div>
   {m.kind==='evaluation' && <div><dt>재현 상태</dt><dd>{stateLabel(record.reproduction)}</dd></div>}
  </dl>{info.submission && <div className="submission-history-summary"><h3>당시 제출 정보</h3><StructuredData data={info.submission}/></div>}</aside></div>
  <Notes notes={info.notes}/>
  {record.parent && <section className="panel lineage-panel"><div><span className="eyebrow">기준 실험</span><a href={recordHref(record.parent)}>이 실험의 비교 기준 확인</a></div><a className="btn" href={href('compare',{a:record.parent,b:record.record_id})}>기준과 결과 비교</a></section>}
 </div>;
}

function Reproduction({record,info,onChange}) {
 const [reason,setReason]=useState(''),[busy,setBusy]=useState(false),[settingsOpen,setSettingsOpen]=useState(false);
 const toast=useToast();
 const m=record.manifest;
 const pin=async()=>{setBusy(true);try{await api(`/replays/${record.record_id}/pin`,{method:record.pinned_at?'DELETE':'POST',body:record.pinned_at?undefined:{reason}});onChange();}catch(e){toast(e.message,true);}finally{setBusy(false);}};
 return <div className="evidence-stack">
  <section className="panel"><div className="panel-heading"><div><h2>재현 상태</h2><p>기록의 코드·설정·데이터셋으로 다시 실행한 검증 이력입니다.</p></div><Tag className={record.reproduction==='reproduced'?'tag-ok':''}>{stateLabel(record.reproduction)}</Tag></div>
   {record.reproductions.length?<div className="reproduction-history">{record.reproductions.map(r=><article key={r.reproduction_id}><div className="section-heading"><strong>{stateLabel(r.status)}</strong><span>{fmtTime(r.requested_at)} · {creatorLabel(r.requested_by)}</span></div>{r.error&&<p className="notice error">{r.error}</p>}{r.comparison?.reasons?.length>0&&<ul>{r.comparison.reasons.map((reason,i)=><li key={i}>{reason}</li>)}</ul>}<div className="actions">{r.job_id&&<a className="text-action" href={href('jobs',{job:r.job_id})}>작업 상세</a>}{r.result_record_id&&<a className="text-action" href={href('compare',{a:record.record_id,b:r.result_record_id})}>재현 결과와 비교</a>}</div></article>)}</div>:
    <div className="empty-state"><strong>아직 서버 재현 결과가 없습니다.</strong><p>{m.kind==='evaluation'?'상단의 재현 요청으로 동일한 실험을 서버에서 실행할 수 있습니다.':'이 자료는 이전 실행의 결과를 보관한 기록입니다.'}</p></div>}
  </section>
  {Object.keys(info.config||{}).length>0&&<><div className="actions"><Button onClick={()=>setSettingsOpen(true)}>실행 설정·프롬프트 보기</Button></div><Modal id="pipeline-settings" open={settingsOpen} title="실행 설정과 프롬프트" onClose={()=>setSettingsOpen(false)}><PipelineView config={info.config}/></Modal></>}
  <details className="panel technical-details"><summary>재현에 사용한 코드</summary><dl className="property-list"><div><dt>실행 코드 커밋</dt><dd className="mono break-all">{m.code?.commit||'당시 커밋 정보 없음'}</dd></div><div><dt>추가 코드 변경</dt><dd>{m.code?.dirty?'변경분 포함':'없음'}</dd></div><div><dt>기록 커밋</dt><dd className="mono break-all">{record.git_commit||'—'}</dd></div><div><dt>Python</dt><dd>{m.environment?.python||'—'}</dd></div></dl></details>
  {m.kind==='evaluation'&&!record.reproduction_of&&<section className="panel"><div className="panel-heading"><div><h2>제출 후보</h2><p>제출에 사용할 실험을 고정하고 제출 설정에서 확정합니다.</p></div></div>{!record.pinned_at&&record.reproduction!=='reproduced'&&<Field label="재현 전 고정 사유"><TextArea value={reason} onChange={e=>setReason(e.target.value)} placeholder="검증을 대신한 확인 근거를 입력하세요"/></Field>}<div className="actions"><Button className="btn btn-primary" busy={busy} disabled={!record.pinned_at&&record.reproduction!=='reproduced'&&!reason.trim()} onClick={pin}>{record.pinned_at?'제출 후보 고정 해제':'제출 후보로 고정'}</Button>{record.pinned_at&&<a className="btn" href={href('submission',{record:record.record_id})}>제출 설정</a>}</div></section>}
  <details className="panel technical-details"><summary>재현 원본 파일 {Object.keys(m.files).length}개</summary><div className="file-download-list">{Object.entries(m.files).map(([path,file])=><a key={path} href={`/api/replays/${record.record_id}/files/${path}`} download><span>{path}</span><small>{sizeLabel(file.bytes)}</small></a>)}</div></details>
 </div>;
}

export function RecordDetail({id,active,onBack}) {
 const {params}=useRoute(),{finished}=useJobs(),toast=useToast();
 const tabsRef=useRef(null);
 const detail=useAsync(signal=>api(`/replays/${id}`,{signal}),[id,finished],{enabled:active,keep:false});
 const model=useAsync(signal=>api(`/replays/${id}/view`,{signal}),[id],{enabled:active,keep:false});
 const record=detail.data,info=model.data;
 const [requesting,setRequesting]=useState(false);
 useEffect(()=>{const nav=tabsRef.current,target=nav?.querySelector('[aria-current="page"]');if(nav&&target)nav.scrollTo({left:target.offsetLeft-(nav.clientWidth-target.offsetWidth)/2});},[id,params.get('tab'),info]);
 const reproduce=async()=>{setRequesting(true);try{await api(`/replays/${id}/reproduce`,{method:'POST',body:{}});detail.reload();toast('서버에 재현을 요청했습니다.');}catch(e){toast(e.message,true);}finally{setRequesting(false);}};
 if(!record||!info)return <section className="view-section lab-page"><header className="page-head"><div><ScreenTitle>{record?.title||'실험 결과'}</ScreenTitle></div><Button onClick={onBack}>목록</Button></header><LoadState loading={detail.loading||model.loading} error={detail.error||model.error} retry={()=>{detail.reload();model.reload();}}>실험 결과를 불러오는 중입니다.</LoadState></section>;
 const m=record.manifest;
 const available=new Set(info.views.map(v=>v.key));
 const tabs=[['overview','결과 요약'],['documents','파싱'],['chunks','청킹'],['vectors','임베딩'],['questions','문항·검색 결과'],['stages','단계별 입출력'],['work','작업 결과'],['reports','분석 자료'],['reproduction','재현·제출']].filter(([key])=>['overview','reproduction'].includes(key)||available.has(key));
 const requested={config:available.has('documents')?'documents':'reproduction',code:'reproduction'}[params.get('tab')]||params.get('tab')||'overview';
 const tab=tabs.some(([key])=>key===requested)?requested:'overview';
 const onTab=key=>setRouteParams({tab:key==='overview'?null:key});
 const canReproduce=m.kind==='evaluation'&&m.files['config.yaml']&&m.files['dataset.jsonl']&&m.code?.commit&&!record.reproduction_of;
 return <section id="view-records" className="view-section lab-page detail-page">
  <div className="record-breadcrumb"><button className="text-action" onClick={onBack}>실험 결과</button><span>/</span><span>{info.category_label}</span></div>
  <header className="page-head"><div><div className="title-tags"><span className="subtle-badge">{info.category_label}</span>{m.kind==='evaluation'&&<Tag className={record.reproduction==='reproduced'?'tag-ok':''}>{stateLabel(record.reproduction)}</Tag>}{record.pinned_at&&<Tag className="tag-ok">제출 후보</Tag>}</div><ScreenTitle className="experiment-title" aria-label={record.title}>{record.title.split(/\s+·\s+/).map((part,i)=><span className="title-unit" key={i}>{part}</span>)}</ScreenTitle><p>{creatorLabel(record.shared_by||record.owner)} · {fmtTime(record.created_at)}{record.dataset_name?` · ${record.dataset_name}`:''}</p></div><div className="actions">{record.parent&&<a className="btn" href={href('compare',{a:record.parent,b:id})}>기준과 비교</a>}{canReproduce&&<Button className="btn btn-primary" busy={requesting||record.reproduction==='reproducing'} onClick={reproduce}>{record.reproduction==='reproducing'?'재현 실행 중':'서버 재현 요청'}</Button>}</div></header>
  <nav ref={tabsRef} className="result-tabs" aria-label="실험 결과 보기">{tabs.map(([key,label])=><button type="button" key={key} aria-current={tab===key?'page':undefined} onClick={()=>onTab(key)}>{label}</button>)}</nav>
  <div className="result-tab-panel" key={`${id}-${tab}`}>
   {tab==='overview'&&<Overview record={record} info={info} onTab={onTab}/>}
   {tab==='documents'&&<Documents id={id} info={info}/>}
   {tab==='chunks'&&<Chunks id={id} info={info} initialQuery={params.get('q')||''}/>}
   {tab==='vectors'&&<Vectors id={id} files={m.files}/>}
   {tab==='questions'&&<Questions id={id} generated={m.generate} initialQuery={params.get('q')||''}/>}
   {tab==='stages'&&<Stages id={id} initialQuery={params.get('q')||''}/>}
   {tab==='reports'&&<Reports id={id}/>}
   {tab==='work'&&<WorkResults id={id}/>}
   {tab==='reproduction'&&<Reproduction record={record} info={info} onChange={detail.reload}/>}
  </div>
 </section>;
}
