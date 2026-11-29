import { ExperimentTitle } from "../components/ExperimentTitle.jsx";
import { reproductionLabel } from "../lib/labels.js";
import {PersonalOpenAIUsage} from '../components/PersonalOpenAI.jsx';
import {savedPersonalKeyHeaders} from '../lib/personal-openai.js';
import {VerificationEvidence} from '../components/AnalysisReports.jsx';
import {SettingsInspector} from '../components/SettingsInspector.jsx';
import { useEffect, useRef, useState } from "react";
import { useToast } from "../components/feedback.jsx";
import { MetricCards, ReproductionTag } from "../components/RecordSummary.jsx";
import { Modal } from "../components/Modal.jsx";
import { Field, TextArea } from "../components/form.jsx";
import { Button, LoadState, PageHeader, Panel, SectionHeading, TabBar, Tag } from "../components/ui.jsx";
import { Chunks, Documents, Vectors } from "../components/RecordReaders.jsx";
import { QuestionMap } from "../components/QuestionMap.jsx";
import { PipelineSummary } from "../components/PipelineCharts.jsx";
import { Questions } from "../components/QuestionReader.jsx";
import { Stages, Reports } from "../components/RecordEvidence.jsx";
import { ConditionMeasures, RawFields } from "../components/ReportMeasures.jsx";
import { WorkResults } from "../components/WorkResults.jsx";
import { DocumentText, StructuredData } from "../components/ResultData.jsx";
import { api, session, useSession } from "../lib/api.js";
import { creatorLabel, fmtTime, formatValue, pusherLabel, shortSha, sizeLabel } from "../lib/format.js";
import { useAsync } from "../lib/hooks.js";
import { useJobs } from "../lib/jobs.js";
import { recordHref } from "../lib/records.js";
import { href, navigate, recordTabHref, useScreenParams } from "../lib/router.js";

function Notes({notes}) {
 const [open,setOpen]=useState(false);
 if(!notes?.length)return null;
 const first=notes[0],content=first.content;
 const observation=typeof content==='object'?(content.observed_result||content.conclusion||content.decision_rationale||''):typeof content==='string'?content:first.text||'';
 return <><Panel><SectionHeading title="관찰과 판단" description={observation && `${String(observation).slice(0,180)}${String(observation).length>180?'…':''}`}>
   <Button onClick={()=>setOpen(true)}>기록 읽기</Button>
 </SectionHeading></Panel>
 <Modal size="wide" id="experiment-notes" open={open} title="관찰과 판단" onClose={()=>setOpen(false)}>{notes.map((note,i)=><div className="experiment-note" key={i}>{note.content?<StructuredData data={note.content}/>:<DocumentText text={note.text}/>}</div>)}</Modal></>;
}

function Overview({record,info,onTab,charts}) {
 const m=record.manifest;
 const note = info.notes?.find(n=>n.verdict || n.decision || n.content?.verdict || n.content?.decision);
 const verdict = note?.verdict || note?.content?.verdict, decision = note?.decision || note?.content?.decision;
 const reason = note?.content?.decision_rationale?.replace(/재현(?:용)?\s+커밋\s+[a-f0-9]{40}\.?/g, "").trim();
 return <div className="evidence-stack"><Panel className="decision-summary"><SectionHeading title="기록된 판단">
   {(verdict || decision) && <Tag>{verdict ? formatValue(verdict,"verdict") : "결과 판단 미기록"}</Tag>}
   {(verdict || decision) && <Tag>{decision ? "채택 판단 · "+formatValue(decision,"decision") : "채택 판단 미기록"}</Tag>}
 </SectionHeading><p>{reason || (verdict || decision ? "판단 이유 미기록" : "판단 미기록")}</p></Panel>
 {info.condition_measures && <Panel><SectionHeading title="비교 조건별 결과" description="충족 수는 평가 가능 문항 기준입니다. 근거 수와 입력 토큰은 값이 저장된 문항의 평균입니다."/><ConditionMeasures rows={info.condition_measures.rows} aggregate/></Panel>}
 {charts}
 <MetricCards metrics={record.metrics} coverage={info.context_coverage} overview/>
 {info.category === "web_experiment_published" && <RawFields data={record.metrics||{}}/>}
  <div className="overview-layout"><Panel><SectionHeading title="실험 요약"><Tag tone={m.kind === "evaluation" ? "info" : "neutral"}>{info.category_label}</Tag></SectionHeading>
    {info.description?<div className="research-question"><span className="eyebrow">실험 가설</span><DocumentText text={info.description}/></div>:info.question?<div className="research-question"><span className="eyebrow">실험 질문</span><h3>{info.question}</h3></div>:<p className="muted">저장된 결과와 처리 과정을 아래에서 확인할 수 있습니다.</p>}
    {m.conclusion && <div className="research-conclusion"><span className="eyebrow">결론</span><DocumentText text={m.conclusion}/></div>}
    <div className="result-shortcuts">{[["documents","파싱 본문","사용한 설정과 페이지별 본문"],["chunks","청킹 결과","청킹 설정과 실제 청크"],["questions","문항별 결과","질문·답변과 검색 근거"],["reports","분석 자료","실험 비교표와 분석 결과"]].filter(([key])=>info.views.some(v=>v.key===key)).map(([key,title,note])=><button type="button" key={key} onClick={()=>onTab(key)}><strong>{title}</strong><span>{note}</span><small>{info.views.find(v=>v.key===key)?.count?.toLocaleString('ko') || '결과'} 보기</small></button>)}</div>
  </Panel><Panel as="aside" className="experiment-facts"><SectionHeading title="실행 정보"/><dl className="property-list">
   {info.counts.map(c=><div key={c.label}><dt>{c.label}</dt><dd>{c.value.toLocaleString('ko')}개</dd></div>)}
   {record.dataset_name && <div><dt>데이터셋</dt><dd>{record.dataset_name}</dd></div>}
   {m.kind==='evaluation' && <><div><dt>답변 생성</dt><dd>{m.generate?'포함':'검색 평가만 실행'}</dd></div><div><dt>반복</dt><dd>{m.repeats}회</dd></div></>}
   <div><dt>실행 시각</dt><dd>{fmtTime(record.created_at)}</dd></div><div><dt>푸시한 사람</dt><dd>{pusherLabel(record)}</dd></div><div><dt>커밋 작성자</dt><dd>{creatorLabel(record.owner)}</dd></div>
   {m.kind==='evaluation' && <div><dt>재현 상태</dt><dd>{reproductionLabel(record.reproduction)}</dd></div>}
  </dl>{info.submission && <div className="submission-history-summary"><h3>당시 제출 정보</h3><StructuredData data={info.submission}/></div>}</Panel></div>
  <Notes notes={info.notes}/>
  {record.parent && <Panel className="lineage-panel"><div><span className="eyebrow">기준 실험</span><a href={recordHref(record.parent)}>이 실험의 비교 기준 확인</a></div>{info.parent_comparison && <Button href={href('compare',{a:record.parent,b:record.record_id})}>{info.parent_comparison==="report"?"기록된 전후 분석 보기":"기준과 결과 비교"}</Button>}</Panel>}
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
 return <div className="evidence-v3 reproduction-workspace">{m.kind==='evaluation'&&<div className="reproduction-primary-grid"><Panel><SectionHeading title="서버 재현" eyebrow="1 · 같은 조건으로 확인"><ReproductionTag state={record.reproduction}/></SectionHeading><p>저장한 문서·청크·벡터와 질문셋으로 다시 실행하고 결과를 비교합니다.</p><dl className="stage-facts"><div><dt>질문</dt><dd>{m.dataset?.cases?.toLocaleString('ko')||'—'}문항</dd></div><div><dt>답변 생성</dt><dd>{m.generate?'포함':'생략 · 검색 평가'}</dd></div><div><dt>기록 코드</dt><dd><code title={m.code?.commit}>{shortSha(m.code?.commit)}</code></dd></div><div><dt>서버 코드</dt><dd><code title={plan.data?.server_commit}>{shortSha(plan.data?.server_commit)}</code></dd></div></dl>
 <LoadState loading={plan.loading} error={plan.error} retry={plan.reload}>실행 조건을 확인하는 중입니다.</LoadState>{plan.data?.issue&&<p className="readiness-note"><strong>실행 조건 확인 필요</strong><span>{plan.data.issue.code==='code'?'기록한 코드와 현재 서버 코드가 다릅니다. 기록의 코드 버전을 서버에 배포한 뒤 재현할 수 있습니다.':plan.data.issue.message}</span></p>}
 {latest&&<div className="latest-reproduction"><strong>{reproductionLabel(latest.status)}</strong><span>{fmtTime(latest.requested_at)}</span>{latest.error&&<p>{latest.error}</p>}{latest.result_record_id&&<a href={href('compare',{a:record.record_id,b:latest.result_record_id})}>재현 결과 비교 →</a>}</div>}
 <PersonalOpenAIUsage required={requiresOpenAI} returnTo={returnTo}/>
 <Button variant="primary" busy={requesting||record.reproduction==='reproducing'} disabled={!plan.data?.ready||keyMissing} onClick={()=>onReproduce(requiresOpenAI)}>{record.reproduction==='reproducing'?'재현 실행 중':'서버 재현 시작'}</Button></Panel>
 <Panel><SectionHeading title="제출 후보" eyebrow="2 · 사람이 제출 후보 확정">{record.pinned_at&&<Tag tone="ok">고정됨</Tag>}</SectionHeading><p>이 실험을 후보로 고정한 다음 제출 설정에서 사용할 결과를 확정합니다.</p>{!record.pinned_at&&!verified&&<Field label="재현 전 고정 사유" note="서버 재현 전에는 커밋된 대조 자료 등 직접 확인한 근거를 남겨 주세요."><TextArea value={reason} onChange={e=>setReason(e.target.value)} placeholder="확인한 결과와 고정하려는 이유"/></Field>}<div className="actions"><Button ref={pinTrigger} variant={record.pinned_at ? "danger" : "primary"} busy={busy} disabled={!record.pinned_at&&!verified&&!reason.trim()} onClick={pin}>{record.pinned_at?'후보 고정 해제':'제출 후보로 고정'}</Button>{record.pinned_at&&<Button href={href('submission',{record:record.record_id})}>제출 설정으로 이동 →</Button>}</div><p className="proof-caption">제출에 사용한 벡터 캐시는 평가가 끝난 뒤에도 유지합니다.</p></Panel></div>}
 {proof&&<Panel><SectionHeading title="커밋 기반 검증" eyebrow="기록에 포함된 대조 자료"
   description={<>{proof.questions?.toLocaleString('ko')}문항 · {proof.chunks?.toLocaleString('ko')}청크 · {proof.checks?.length}개 항목을 대조한 자료가 있습니다.</>}>
   <Button onClick={()=>setModal('proof')}>대조 내용 보기</Button>
 </SectionHeading></Panel>}
 <div className="reproduction-resources"><button type="button" onClick={()=>setModal('settings')}><strong>실행 설정·프롬프트</strong><span>단계별 조건을 읽습니다.</span></button><button type="button" onClick={()=>setModal('files')}><strong>공유한 산출물</strong><span>내용 ID와 원본 파일을 확인합니다.</span></button></div>
 <Modal size="wide" id="reproduction-proof" open={modal==='proof'} title="커밋에 포함된 재현 대조" onClose={()=>setModal('')}><VerificationEvidence proof={proof||{}} id={record.record_id}/></Modal><Modal size="wide" id="pipeline-settings" open={modal==='settings'} title="실행 설정과 프롬프트" onClose={()=>setModal('')}><SettingsInspector config={info.config}/></Modal><Modal size="wide" id="replay-assets" open={modal==='files'} title="공유한 산출물" onClose={()=>setModal('')}><div className="shared-asset-list">{Object.entries(refs).map(([path,ref])=><a key={path} href={`/api/replays/${record.record_id}/assets/${ref.kind}/${ref.id}.${ref.ext}`} download><div><strong>{path.split('/').at(-1)}</strong><span>experiment-data/{ref.kind}/</span><code>{ref.id.slice(0,16)}…</code></div><span>{sizeLabel(ref.bytes)} ↓</span></a>)}</div></Modal></div>;
}

export function RecordDetail({id,active,onBack,picking=false,returnRecord=''}) {
 const params=useScreenParams(active),{finished}=useJobs(),toast=useToast();
 const pageRef=useRef(null);
 const detail=useAsync(signal=>api(`/replays/${id}`,{signal}),[id,finished],{enabled:active});
 const model=useAsync(signal=>api(`/replays/${id}/view`,{signal}),[id],{enabled:active,keep:false});
 const record=detail.data,info=model.data;
 const [requesting,setRequesting]=useState(false);
 useEffect(()=>{if(active&&record){const title=pageRef.current?.querySelector('h1');title?.focus({preventScroll:true});window.scrollTo({top:0});}},[id,active,Boolean(record)]);
 const reproduce=async requiresOpenAI=>{setRequesting(true);try{await api(`/replays/${id}/reproduce`,{method:'POST',body:{},headers:requiresOpenAI===false?undefined:savedPersonalKeyHeaders()});detail.reload();toast('서버에 재현을 요청했습니다.');}catch(e){if(e.status===422)api('/session',{fresh:true}).then(current=>session.set(prior=>({...prior,...current,loaded:true}))).catch(()=>{});toast(e.message,true);}finally{setRequesting(false);}};
 if(!record||!info)return <section className="view-section lab-page"><PageHeader
    back={{ label: "목록", onClick: onBack }}
    title={record?.title||'실험 결과'}
  /><LoadState loading={detail.loading||model.loading} error={detail.error||model.error} retry={()=>{detail.reload();model.reload();}}>실험 결과를 불러오는 중입니다.</LoadState></section>;
 const m=record.manifest;
 const available=new Set(info.views.map(v=>v.key));
 const tabs=[['overview','결과 요약'],['documents','파싱'],['chunks','청킹'],['vectors','임베딩'],['questions','문항·검색 결과'],['stages','단계별 입출력'],['work','작업 결과'],['reports','분석 자료'],['reproduction',m.kind==='evaluation'?'재현·제출':'설정·파일']].filter(([key])=>['overview','reproduction'].includes(key)||available.has(key));
 const requested={config:available.has('documents')?'documents':'reproduction',code:'reproduction'}[params.get('tab')]||params.get('tab')||'overview';
 const tab=tabs.some(([key])=>key===requested)?requested:'overview';
 const hasQuestions=available.has("questions") && m.files["results.jsonl"]?.rows!==0;
 const baseline=info.parent_comparison==="questions"?record.parent:undefined;
 const reportParent=Boolean(record.parent && !baseline);
 const map=hasQuestions && <QuestionMap id={id} baseline={baseline} params={params} overview={tab==="overview"} reportParent={reportParent}/>;
 const funnel=hasQuestions && <PipelineSummary id={id} baseline={baseline} reportParent={reportParent}/>;
 const onTab=key=>navigate(recordTabHref(id,key==="overview"?null:key),{replace:true});
 const canReproduce=m.kind==='evaluation'&&m.files['config.yaml']&&m.files['dataset.jsonl']&&m.code?.commit&&!record.reproduction_of;
 return <section ref={pageRef} id="view-records" className="view-section lab-page detail-page">
  <PageHeader
    back={{ label: "실험 목록", onClick: onBack }}
    notice={picking&&<aside className="candidate-review-banner" aria-label="제출 후보 검토"><div><strong>{m.kind!=='evaluation'?'평가 실험을 선택해 주세요.':record.pinned_at?'제출 후보로 고정된 실험입니다.':'이 실험을 제출 후보로 검토하고 있습니다.'}</strong><p>{m.kind!=='evaluation'?'분석 자료는 제출 후보로 고정할 수 없습니다. 실험 목록에서 평가 실험을 찾아 주세요.':record.pinned_at?'제출 설정으로 돌아가 이 기록의 준비 상태를 확인하세요.':'결과와 재현 상태를 확인한 뒤 직접 후보로 고정하세요. 고정만으로 제출되지는 않습니다.'}</p></div><div className="actions">{m.kind==='evaluation'&&(record.pinned_at?<Button variant="primary" href={href('submission',{record:id,step:2})}>이 후보로 제출 준비</Button>:tab!=='reproduction'&&<Button onClick={()=>onTab('reproduction')}>재현·고정 조건 확인</Button>)}<Button href={href('submission',{record:returnRecord,step:2})}>선택 취소</Button></div></aside>}
    badges={<><Tag tone={m.kind === "evaluation" ? "info" : "neutral"}>{info.category_label}</Tag>{m.kind==='evaluation'&&<ReproductionTag state={record.reproduction}/>}{record.pinned_at&&<Tag tone="ok">제출 후보</Tag>}</>}
    title={<ExperimentTitle title={record.title}/>}
    titleLabel={record.title}
    description={<>Git 작성자 {creatorLabel(record.owner)} · {fmtTime(record.created_at)}{m.dataset?.cases?` · ${m.dataset.cases}문항`:''}</>}
    actions={<>{info.parent_comparison&&<Button href={href('compare',{a:record.parent,b:id})}>{info.parent_comparison==="report"?"기록된 전후 분석 보기":"기준과 비교"}</Button>}{canReproduce&&tab!=='reproduction'&&<Button variant="primary" onClick={()=>onTab('reproduction')}>재현·제출</Button>}</>}
  />
  <TabBar navigation className="detail-tabs" label="실험 결과 보기" value={tab} onChange={onTab}
    options={tabs}/>
  <div className="result-tab-panel" key={`${id}-${tab}`}>
   {tab==='overview'&&<Overview record={record} info={info} onTab={onTab} charts={<>{map}{funnel}</>}/>}
   {tab==='documents'&&<Documents id={id} info={info} params={params} active={active}/>}
   {tab==='chunks'&&<Chunks id={id} info={info} params={params} active={active}/>}
   {tab==='vectors'&&<Vectors id={id} files={m.files} info={info} params={params} active={active}/>}
   {tab==='questions'&&<div className="evidence-stack">{map}<Questions id={id} generated={m.generate} baseline={baseline} params={params} active={active}/></div>}
   {tab==='stages'&&<div className="evidence-stack">{funnel}<Stages id={id} info={info} params={params} active={active}/></div>}
   {tab==='reports'&&<Reports id={id} info={info} initialPath={params.get("material") || ""}/>}
   {tab==='work'&&<WorkResults id={id}/>}
   {tab==='reproduction'&&<Reproduction record={record} info={info} returnTo={href('records',{id,tab:'reproduction',purpose:picking?'submission':null,return_record:picking?returnRecord:null})} onChange={result=>{if(result)detail.set(current=>({...current,...result}));detail.reload();}} onReproduce={reproduce} requesting={requesting}/>}
  </div>
 </section>;
}
