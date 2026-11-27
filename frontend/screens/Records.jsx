import { ExperimentTitle } from "../components/ExperimentTitle.jsx";
import { useEffect, useRef, useState, useMemo } from "react";
import { Field, Select, TextInput } from "../components/form.jsx";
import { Button, LoadState, ScreenTitle, Tag } from "../components/ui.jsx";
import { MetricLabel } from "../components/MetricLabel.jsx";
import { Pager } from "../components/RecordEvidence.jsx";
import { useToast } from "../components/feedback.jsx";
import { api, useSession, sessionIdentity } from "../lib/api.js";
import { creatorLabel, pusherLabel, fmtTime } from "../lib/format.js";
import { useAsync, useQueryPage } from "../lib/hooks.js";
import { useSearchQuery } from "../lib/search.js";
import { fmtMetric, recordHref } from "../lib/records.js";
import { href, navigate, setRouteParams, useRoute, useScreenParams } from "../lib/router.js";
import { RecordDetail } from "./RecordDetail.jsx";

export function ReproductionTag({state}) {
 const labels={shared:'재현 전',reproducing:'재현 중',reproduced:'재현 확인',diverged:'결과 차이',failed:'재현 실패',reproduction:'재현 실행'};
 return <Tag className={state==='reproduced'?'tag-ok':state==='failed'||state==='diverged'?'tag-err':''}>{labels[state]||state}</Tag>;
}
export const isEvaluation = r => r.kind==='evaluation';
export const resultType = r => isEvaluation(r)?'평가 실험':r.origin?.kind==='web_experiment_published'?'분석 보고서':'이전 자료';
export function RecordResult({record:r}) {
 if(r.metrics?.['hit@5']!=null)return <div className="inline-metrics"><span><MetricLabel metric="hit@5"/><strong>{(r.metrics['hit@5']*100).toFixed(1)}%</strong></span>{r.metrics['context_evidence_complete_rate']!=null&&<span><MetricLabel metric="context_evidence_complete_rate"/><strong>{(r.metrics['context_evidence_complete_rate']*100).toFixed(1)}%</strong></span>}</div>;
 const cases=r.metrics?.n_cases||r.metrics?.n_questions||r.cases;
 return <div className="result-description">{cases?`${cases.toLocaleString('ko')}문항 분석`:'저장된 분석 결과'}<small>{r.kind==='attachment'?'비교표·관찰·분석 자료':'문항별 실행 결과'}</small></div>;
}

export function SyncStatus({last,onSync}) {
 const [busy,setBusy]=useState(false),toast=useToast();
 const sync=async()=>{setBusy(true);try{const result=await api('/replays/sync',{method:'POST'});toast(`새 기록 ${result.added.length}개를 확인했습니다.`);onSync();}catch(e){toast(e.message,true);}finally{setBusy(false);}};
 return <div className="sync-status"><span className={`connection-dot ${last?.error?'is-error':''}`}/><span>{last?.error?'저장소 동기화 확인 필요':last?.finished_at?`${fmtTime(last.finished_at)} 동기화`:'저장소 연결 확인 중'}</span><Button className="btn btn-sm" busy={busy} onClick={sync}>새 기록 확인</Button>{last?.error&&<details><summary>오류 상세</summary><p>{last.error}</p></details>}</div>;
}

function RecordList({active,picking,returnRecord}) {
 const route=useRoute(),session=useSession();
 const pageRef=useRef(null);
 useEffect(()=>{if(active){pageRef.current?.querySelector('h1')?.focus({preventScroll:true});window.scrollTo({top:0});}},[active,picking]);
 const search=useSearchQuery(''),query=search.query;
 const [dataset,setDataset]=useState(''),[category,setCategory]=useState(route.params.get('category')||''),[status,setStatus]=useState(''),[sort,setSort]=useState('recent'),[chosen,setChosen]=useState([]),[archive,setArchive]=useState(false);
 const effectiveCategory=picking?'evaluation':category;
 const filterKey=JSON.stringify([sessionIdentity(session.google_user),query,dataset,effectiveCategory,archive,sort,status]);
 const [offset,setOffset]=useQueryPage(filterKey);
 const summary=useAsync(signal=>api('/replays/summary',{signal}),[],{enabled:active});
 const datasets=useAsync(signal=>api('/replays/datasets',{signal}),[],{enabled:active});
 const listQuery={q:query,dataset,category:effectiveCategory,scope:!picking&&archive?'all':'experiments',sort,limit:20,compact:true,
  ...(status==='reproduced'?{reproduction:'reproduced'}:{}),...(status==='pinned'?{pinned:true}:{})};
 const list=useAsync(signal=>api('/replays',{signal,query:{...listQuery,offset}}).then(result=>({...result,_filterKey:filterKey})),[filterKey,offset],{enabled:active});
 const currentData=list.data?._filterKey===filterKey?list.data:undefined;
 const rows=currentData?.records||[];
 const ahead=useMemo(()=>new AbortController(),[filterKey,active]);
 useEffect(()=>()=>ahead.abort(),[ahead]);
 const previewNext=()=>{
  if(!active||list.loading||!currentData||offset+20>=currentData.total||ahead.signal.aborted)return;
  api('/replays',{signal:ahead.signal,query:{...listQuery,offset:offset+20}}).catch(()=>{});
 };
 // Only one inexpensive page ahead while reading the unfiltered list; filtered lists preload on intent.
 useEffect(()=>{
  if(query||dataset||category||archive||status||sort!=='recent'||!active||list.loading)return;
  const timer=setTimeout(previewNext,250);return()=>clearTimeout(timer);
 },[currentData,list.loading,offset,filterKey,active]);

 const choose=r=>setChosen(previous=>previous.some(v=>v.record_id===r.record_id)?previous.filter(v=>v.record_id!==r.record_id):[...previous.slice(-1),r]);
 const compare=()=>navigate(href('compare',{a:chosen[0].record_id,b:chosen[1].record_id}));
 const reload=()=>{list.reload();summary.reload();};
 const reviewHref=r=>href('records',{id:r.record_id,tab:'reproduction',purpose:'submission',return_record:returnRecord});
 return <section ref={pageRef} id="view-records" className="view-section lab-page results-page">
  <header className="page-head"><div><p className="eyebrow">{picking?'제출 설정 · 실험 선택':'EXPERIMENTS'}</p><ScreenTitle>{picking?'제출할 실험 찾기':'실험 결과'}</ScreenTitle><p>{picking?'고정된 후보는 바로 선택하고, 다른 실험은 결과와 고정 조건을 먼저 확인하세요.':'무엇을 바꿨고, 어떤 결과를 얻었는지 확인합니다.'}</p></div>{picking?<a className="btn" href={href('submission',{record:returnRecord,step:2})}>선택 취소 · 제출 설정으로</a>:<SyncStatus last={currentData?.last_sync||summary.data?.last_sync} onSync={reload}/>}</header>
  {picking?<p className="candidate-picker-guide">여기서 기록을 선택해도 제출되지는 않습니다. 제출 설정에서 준비 상태를 확인한 뒤 확정합니다.</p>:<div className="result-category-tabs" aria-label="결과 종류">{[['','전체 실험',summary.data?.experiments],['evaluation','평가 실험',(summary.data?.categories?.web_experiment||0)+(summary.data?.categories?.server_experiment||0)],['web_experiment_published','분석 보고서',summary.data?.categories?.web_experiment_published]].map(([value,label,count])=><button type="button" key={value} aria-pressed={category===value} onClick={()=>{setCategory(value);setArchive(false);}}>{label}<span>{count??'—'}</span></button>)}</div>}
  <section className="panel record-list-panel" aria-busy={list.loading}><div className="lab-toolbar">
   <div className="search-control"><span aria-hidden="true">⌕</span><TextInput type="search" aria-label="실험 검색" {...search.bind} placeholder="실험 제목이나 기록 ID 검색"/></div>
   <Field label="데이터셋"><Select value={dataset} onChange={e=>setDataset(e.target.value)}><option value="">전체 데이터셋</option>{(datasets.data||[]).map(d=><option key={d.dataset_name} value={d.dataset_name}>{d.dataset_name}</option>)}</Select></Field>
   <Field label="정렬"><Select value={sort} onChange={e=>setSort(e.target.value)}><option value="recent">최근 실험순</option><option value="hit@5">검색 적중률 높은 순</option><option value="context_evidence_complete_rate">근거 충족률 높은 순</option><option value="latency_p50_ms">응답 시간 빠른 순</option></Select></Field>
   <Field label="검증 상태"><Select value={status} onChange={e=>setStatus(e.target.value)}><option value="">전체 상태</option><option value="reproduced">재현 확인</option><option value="pinned">제출 후보</option></Select></Field>
  </div>
  <div className="table-heading"><span>{list.loading&&!currentData?'목록을 불러오는 중입니다.':`${(currentData?.total||0).toLocaleString('ko')}개 실험${archive?' · 이전 자료 포함':''}`}</span><span className="muted" role={list.loading&&currentData?"status":undefined}>{list.loading&&currentData?"목록을 불러오는 중입니다.":picking?"제출 후보로 고정할 수 있는 평가 실험입니다.":"두 실험을 선택해 비교할 수 있습니다."}</span></div>
  <LoadState loading={list.loading&&!currentData} error={list.error} retry={list.reload}>실험 결과를 불러오는 중입니다.</LoadState>
  {rows.length>0?<div className="table-scroll"><table className={`result-table experiment-table${picking?' candidate-picker-table':''}`}><thead><tr><th className="select-column"><span className="sr-only">{picking?'후보 검토':'비교 선택'}</span></th><th>실험</th><th>주요 결과</th><th>푸시한 사람</th><th>재현</th><th>실행 시각</th></tr></thead><tbody>{rows.map(r=><tr key={r.record_id} className={!picking&&chosen.some(c=>c.record_id===r.record_id)?'selected-row':''}>
   <td className="select-cell">{picking?<span aria-hidden="true">→</span>:<label className="compare-checkbox"><input type="checkbox" aria-label={`${r.title} 비교 선택`} checked={chosen.some(c=>c.record_id===r.record_id)} onChange={()=>choose(r)}/></label>}</td>
   <td><div className="record-type-line"><span className={`type-label ${isEvaluation(r)?'evaluation':'analysis'}`}>{resultType(r)}</span>{r.pinned_at&&<span className="text-badge">제출 후보</span>}</div><a className="record-title" aria-label={r.title} href={picking?reviewHref(r):recordHref(r.record_id)}><ExperimentTitle title={r.title}/></a><small className="record-dataset">{r.dataset_name||r.origin?.dataset||'분석 자료 포함'}</small>{picking&&<div className="candidate-mobile-metrics"><RecordResult record={r}/></div>}{picking&&<div className="candidate-row-action"><a className={`btn${r.pinned_at?' btn-primary':''}`} href={r.pinned_at?href('submission',{record:r.record_id,step:2}):reviewHref(r)}>{r.pinned_at?'이 후보 선택':'결과·고정 조건 확인'}</a><small>{r.pinned_at?'고정됨 · 제출 준비 상태로 이동':r.reproduction==='reproduced'?'재현 확인 · 내용 확인 후 후보로 고정':'재현 전 · 재현하거나 확인 근거를 남겨 고정'}</small></div>}</td>
   <td><RecordResult record={r}/></td><td className="person-cell"><span title="Git 작성자와 동기화 요청자는 실제 푸시한 사람과 다를 수 있습니다.">{pusherLabel(r)}</span></td>
   <td>{isEvaluation(r)?<ReproductionTag state={r.reproduction}/>:<span className="muted">분석 기록</span>}</td><td className="time-cell">{fmtTime(r.created_at)}</td>
  </tr>)}</tbody></table></div>:!list.loading&&!list.error&&<div className="empty-state"><strong>조건에 맞는 실험이 없습니다.</strong><p>{picking?'검색어나 필터를 바꿔 보세요. 평가 실험을 공유한 뒤에 후보로 고정할 수 있습니다.':'검색어 또는 필터를 바꿔 주세요.'}</p><Button onClick={()=>{search.clear();setDataset('');setCategory('');setStatus('');}}>필터 초기화</Button>{picking&&<a className="btn" href={href('submission',{record:returnRecord,step:2})}>제출 설정으로 돌아가기</a>}</div>}
  <Pager offset={currentData?.offset??offset} total={currentData?.total} onChange={setOffset} busy={list.loading} onPreviewNext={previewNext}/>
  </section>
  {!picking&&chosen.length>0&&<div className="comparison-tray"><div><strong>비교할 실험 {chosen.length}/2</strong><span>{chosen.map(r=>r.title).join(' · ')}</span></div><Button className="btn" onClick={()=>setChosen([])}>선택 해제</Button><Button className="btn btn-primary" disabled={chosen.length!==2} onClick={compare}>선택한 실험 비교</Button></div>}
  {!picking&&<details className="archive-access"><summary>이전 이관 자료</summary><p>개별 질의, 단계별 작업, 데이터 버전은 보관 자료로 유지합니다. 기본 목록은 실험 결과만 표시합니다.</p><label><input type="checkbox" checked={archive} onChange={e=>{setArchive(e.target.checked);setCategory('');}}/> 이전 자료까지 목록에 포함</label></details>}
 </section>;
}

export function Records({active}) {
 const params=useScreenParams(active),id=params.get('id'),picking=params.get('purpose')==='submission',returnRecord=params.get('return_record')||'';
 return id?<RecordDetail key={id} id={id} active={active} picking={picking} returnRecord={returnRecord} onBack={()=>setRouteParams({id:null,tab:null,q:null})}/>:<RecordList active={active} picking={picking} returnRecord={returnRecord}/>;
}
