import { useEffect, useRef, useState } from "react";
import { Field, Select, TextInput } from "../components/form.jsx";
import { Button, LoadState, ScreenTitle, Tag } from "../components/ui.jsx";
import { MetricLabel } from "../components/MetricLabel.jsx";
import { deltaDirection, fmtDelta, fmtMetric, formatValue } from "../lib/format.js";
import { fieldLabel, METRICS } from "../lib/labels.js";
import { DocumentText } from "../components/ResultData.jsx";
import { Pager } from "../components/Pager.jsx";
import { Modal } from "../components/Modal.jsx";
import { useSearchQuery } from "../lib/search.js";
import { api } from "../lib/api.js";
import { useAsync, useReplayContent } from "../lib/hooks.js";
import { recordHref, volatileMetric } from "../lib/records.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";

function Picker({a,b,records}) {
 const [left,setLeft]=useState(a||''),[right,setRight]=useState(b||'');
 const input=(value,onChange,label)=> <Field label={label}><Select value={value} onChange={e=>onChange(e.target.value)}><option value="">실험을 선택하세요</option>{value&&!records.some(r=>r.record_id===value)&&<option value={value}>선택한 실험</option>}{records.map(r=><option value={r.record_id} key={r.record_id}>{r.title}</option>)}</Select></Field>;
 return <form className="panel compare-picker" onSubmit={e=>{e.preventDefault();setRouteParams({a:left,b:right});}}>{input(left,setLeft,'A · 기준 실험')}<div className="compare-versus">VS</div>{input(right,setRight,'B · 비교할 실험')}<Button type="submit" className="btn btn-primary" disabled={!left||!right||left===right}>결과 비교</Button>{left&&right&&left===right&&<p className="comparison-hint" role="status">서로 다른 실험 두 개를 선택하세요.</p>}</form>;
}
function MetricComparison({metrics}) {
 const [all,setAll]=useState(false);
 const primary = METRICS.map(metric => metric.key).filter(key => metrics[key]);
 const completeKeys = [...primary, ...Object.keys(metrics).filter(key =>
   !METRICS.some(metric => metric.key === key) && metrics[key].delta !== null && !volatileMetric(key))];
 const keys=all?completeKeys:primary.length?primary:completeKeys.slice(0,6);
 return <section className="panel"><div className="panel-heading"><div><h2>결과 지표</h2><p>A와 B의 측정값과 차이를 비교합니다.</p></div></div>{keys.length?<div className="table-scroll"><table className="result-table metric-comparison-table"><thead><tr><th>지표</th><th>A · 기준</th><th>B · 비교</th><th>변화</th></tr></thead><tbody>{keys.map(key=>{const d=metrics[key],direction=deltaDirection(key,d.delta);return <tr key={key}><th><MetricLabel metric={key} label={METRICS.find(m=>m.key===key)?.label||fieldLabel(key)}/></th><td>{fmtMetric(key,d.a)}</td><td>{fmtMetric(key,d.b)}</td><td className={direction?`delta-${direction}`:''}>{d.delta==null?'비교 불가':fmtDelta(key,d.delta)}</td></tr>;})}</tbody></table></div>:<div className="empty-state"><strong>함께 비교할 수 있는 측정 지표가 없습니다.</strong><p>아래 설정 차이와 첨부된 분석 자료를 확인하세요.</p></div>}{completeKeys.length>keys.length||all?<button className="btn btn-sm comparison-extra-metrics" type="button" aria-pressed={all} onClick={()=>setAll(!all)}>{all?'주요 지표만 보기':`전체 지표 ${completeKeys.length}개 보기`}</button>:null}</section>;
}
const STAGE_NAMES={parse:'파싱',chunking:'청킹',indexes:'임베딩',query:'질문 처리',retrieval:'검색',post:'검색 후처리',context:'근거 선택',prompt:'프롬프트',generation:'답변 생성',validation:'검증',cache:'캐시'};
const OP_NAMES={dense:'벡터 검색',bm25:'키워드 검색',rrf:'순위 결합',rerank_rrf:'재정렬과 기존 순위 결합',expand_evidence_groups:'근거 묶음 확장',group_evidence:'원문 절차·적용 범위 묶기',overlap_next:'다음 구간 겹침',budget:'토큰 예산',manual:'원문 파싱',openai:'OpenAI',structured:'문서 구조 청킹',preserve_tables:'표 보존',merge_scoped:'같은 적용 범위 합치기',split_pages:'페이지로 나누기',text:'본문 사용',compact_evidence:'간결한 근거 프롬프트'};
function ConditionValue({value,path,id}){
 if(value==null)return <span className="muted">설정 없음</span>;
 if(typeof value==='boolean')return <span>{value?'사용':'사용 안 함'}</span>;
 if(path.includes('content_ref')&&typeof value==='string')return <span className="condition-reference"><code title={value}>{value.slice(0,12)}</code><a href={recordHref(id)+'&tab=documents'}>실제 파싱 보기</a></span>;
 if(Array.isArray(value))return <ol className="condition-sequence">{value.map((part,i)=><li key={i}><ConditionValue value={part} path={path} id={id}/></li>)}</ol>;
 if(typeof value==='object')return <dl className="condition-object">{Object.entries(value).map(([key,item])=><div key={key}><dt>{fieldLabel(key)}</dt><dd><ConditionValue value={item} path={path+'.'+key} id={id}/></dd></div>)}</dl>;
 return <span>{OP_NAMES[value]||formatValue(value,path.split('.').at(-1))}</span>;
}
const CONDITION_NAMES={levels:'청크 계층',within:'상위 계층',steps:'처리 순서',chunk:'검색 청크',window:'겹침 구간',group:'근거 묶음',embedder:'임베딩 모델',retrievers:'검색기',fuse:'순위 결합',search:'검색 단계',skip_front_matter:'표지·목차 제외',unit:'길이 단위',op:'연산자',k:'순위 결합 상수',b:'문서 길이 보정',k1:'단어 빈도 보정',chars:'문자 수',include_tables:'표 포함',labeled_models:'모델 제목 보존'};
function conditionName(path){
 const parts=path.split('.'),stage=STAGE_NAMES[parts[0]]||fieldLabel(parts[0]);
 if(path.includes('content_ref'))return [stage,path.endsWith('.chars')?'파싱된 원문 문자 수':'파싱된 원문 내용 참조'];
 const body=parts.slice(1).filter(part=>part!=='params').map(part=>{const operation=part.match(/^(\d+):(.+)$/);return operation?`${Number(operation[1])+1}단계 · ${OP_NAMES[operation[2]]||operation[2]}`:CONDITION_NAMES[part]||fieldLabel(part);});
 return [stage,body.join(' / ')||'사용 연산자'];
}
function SettingsComparison({diff,available,a,b}) {
 const rows=Object.entries(diff||{});
 return <section className="panel settings-comparison"><div className="panel-heading"><div><h2>달라진 실험 조건</h2><p>단계별로 달라진 값만 나란히 표시합니다.</p></div><span className="subtle-badge">{rows.length}개</span></div>{available&&(available.a===false||available.b===false)?<p className="notice">{available.a===false&&available.b===false?'두 실험 모두':available.a===false?'기준 실험에':'비교 실험에'} 실행 설정이 기록되어 있지 않아 같은 조건인지 확인할 수 없습니다.</p>:rows.length?<div className="table-scroll"><table className="condition-comparison-table"><thead><tr><th>단계 · 조건</th><th>기준 실험</th><th>비교 실험</th></tr></thead><tbody>{rows.map(([path,[left,right]])=>{const [stage,label]=conditionName(path);return <tr key={path}><th scope="row" title={path}><span>{stage}</span><strong>{label}</strong></th><td data-label="기준 실험"><ConditionValue value={left} path={path} id={a}/></td><td data-label="비교 실험"><ConditionValue value={right} path={path} id={b}/></td></tr>;})}</tbody></table></div>:<p className="muted">{available?.a&&available?.b?'기록된 실행 설정의 값이 같습니다.':'비교할 실행 설정 차이가 기록되어 있지 않습니다.'}</p>}</section>;
}
function QuestionEvidence({recordId,change,label}){
 const [source,setSource]=useState(0);
 const query = useReplayContent(recordId, 'questions', { q: change.question_id, offset: 0, limit: 50 });
 const row=query.data?.items?.find(item=>item.question_id===change.question_id&&Number(item.repeat||0)===change.repeat),evidence=row?.retrieved||[],chosen=evidence[Math.min(source,evidence.length-1)];
 return <section><h3>{label}</h3><LoadState loading={query.loading} error={query.error} retry={query.reload}>이 문항의 실제 근거를 읽는 중입니다.</LoadState>{row&&<><p className="comparison-source-rank">첫 정답 근거 {row.has_gold?(row.first_gold_rank?`${row.first_gold_rank}위`:'찾지 못함'):'평가 라벨 없음'}</p>{evidence.length>0?<><Field label={`${label} 검색 근거`}><Select value={source} onChange={e=>setSource(Number(e.target.value))}>{evidence.map((item,i)=><option value={i} key={i}>{item.rank||i+1}위 · {item.source_file||'문서 정보 없음'} · PDF {(item.pdf_pages||[item.pdf_page]).filter(Boolean).join(', ')}쪽</option>)}</Select></Field><div className="comparison-source-body reader-scroll"><DocumentText text={chosen?.text||'이 근거에는 본문이 저장되어 있지 않습니다.'}/></div></>:<p className="muted">저장된 검색 근거가 없습니다.</p>}{row.answer&&<div className="comparison-source-answer"><h4>생성 답변</h4><DocumentText text={row.answer}/></div>}<a className="btn btn-sm" href={recordHref(recordId)+'&tab=questions&q='+encodeURIComponent(change.question_id)}>실제 근거·답변 보기</a></>}{!row&&!query.loading&&!query.error&&<p>해당 문항의 상세 결과가 없습니다.</p>}</section>;
}
function ChangedQuestions({questions,a,b,offset,onPage,search,loading}) {
 const [detail,setDetail]=useState(null),{counts,changes}=questions;
 const rank=(change,i)=>change.has_gold?.[i]===false?'평가 없음':change.first_gold_rank[i]?`${change.first_gold_rank[i]}위`:'없음';
 return <section className="panel changed-questions"><div className="panel-heading"><div><h2>문항별 변화</h2><p>공통 {questions.common??'—'}문항 중 결과가 달라진 {questions.all_changes??questions.total??changes.length}문항입니다.</p></div></div><div className="comparison-counts">{[['검색 개선',counts.improved,'positive'],['검색 저하',counts.regressed,'negative'],['검색 순서 변경',counts.retrieval_changed],['답변 변경',counts.answer_changed]].map(([label,n,tone])=><div key={label}><span>{label}</span><strong className={tone||''}>{n}</strong></div>)}</div><p className="proof-caption">검색 개선·저하는 첫 정답 근거가 나온 순위의 변화입니다. 생성 답변의 정답 판정과 별개입니다.</p><div className="search-control"><TextInput type="search" aria-label="비교 문항 검색" placeholder="질문 또는 문항 ID 검색" {...search.bind}/></div>{loading&&<p className="comparison-page-loading" role="status">선택한 문항 페이지를 읽는 중입니다.</p>}
 {changes.length?<><div className="table-scroll" aria-busy={loading}><table className="question-change-table"><thead><tr><th>문항</th><th>기준 정답 순위</th><th>비교 정답 순위</th><th>변화 · 상세</th></tr></thead><tbody>{changes.map(change=><tr key={`${change.question_id}-${change.repeat}`}><td><span className="comparison-question-text" title={change.question}>{change.question}</span></td><td data-label="기준 정답 순위">{rank(change,0)}</td><td data-label="비교 정답 순위">{rank(change,1)}</td><td><div className="question-change-actions">{change.direction==='improved'?<Tag className="tag-ok">개선</Tag>:change.direction==='regressed'?<Tag className="tag-err">저하</Tag>:<Tag>{change.answer_changed?'답변 변경':'검색 변경'}</Tag>}<button type="button" className="text-action" onClick={()=>setDetail(change)} aria-label={`문항 상세 · ${change.question}`}>상세</button></div></td></tr>)}</tbody></table></div><Pager offset={questions.offset??offset} total={questions.total??changes.length} limit={20} onChange={onPage}/></>:<div className="small-empty"><strong>{loading?'문항별 변화 페이지를 읽고 있습니다.':search.query?'검색 조건에 맞는 변경 문항이 없습니다.':'공통 문항에서 달라진 결과가 없습니다.'}</strong>{(counts.only_a>0||counts.only_b>0)&&<p>기준에만 있는 문항 {counts.only_a}개 · 비교에만 있는 문항 {counts.only_b}개</p>}</div>}
 <Modal id="comparison-question" open={!!detail} title="문항별 실제 근거 대조" onClose={()=>setDetail(null)}>{detail&&<><p className="comparison-detail-question">{detail.question}</p><p className="proof-caption">문항 {detail.question_id} · 반복 {detail.repeat+1}회</p><div className="comparison-detail-columns"><QuestionEvidence key={a+detail.question_id} recordId={a} change={detail} label="기준 실험"/><QuestionEvidence key={b+detail.question_id} recordId={b} change={detail} label="비교 실험"/></div></>}</Modal>
 </section>;
}
export function Compare({active}) {
 const {params}=useRoute(),a=params.get('a'),b=params.get('b');
 const search=useSearchQuery(),pageKey=`${a}|${b}|${search.query}`,pairKey=`${a}|${b}`;
 const sectionRef=useRef(null),[visiblePair,setVisiblePair]=useState('');
 const [page,setPage]=useState({key:'',offset:0}),offset=page.key===pageKey?page.offset:0;
 const catalog=useAsync(signal=>api('/replays',{signal,query:{scope:'experiments',limit:200,compact:true}}),[],{enabled:active});
 const result=useAsync(signal=>api('/replays/compare',{signal,query:{a,b,limit:20,summary_only:true}}),[a,b],{enabled:!!(active&&a&&b),keep:true});
 const data=result.data?.a?.record_id===a&&result.data?.b?.record_id===b?result.data:undefined;
 const pages=useAsync(signal=>api('/replays/compare',{signal,query:{a,b,offset,limit:20,q:search.query,questions_only:true}}),[a,b,offset,search.query],{enabled:!!(active&&a&&b&&visiblePair===pairKey),keep:true});
 const questions=pages.data?.a?.record_id===a&&pages.data?.b?.record_id===b?pages.data.questions:data?.questions;
 useEffect(()=>{if(!data||!sectionRef.current)return;const observer=new IntersectionObserver(entries=>{if(entries.some(entry=>entry.isIntersecting))setVisiblePair(pairKey);},{rootMargin:'200px'});observer.observe(sectionRef.current);return()=>observer.disconnect();},[pairKey,Boolean(data)]);
 return <section id="view-compare" className="view-section lab-page compare-page"><header className="page-head"><div><p className="eyebrow">COMPARISON</p><ScreenTitle>실험 비교</ScreenTitle><p>조건과 결과를 나란히 놓고, 개선된 문항과 달라진 근거를 확인합니다.</p></div><a className="btn" href={href('records')}>실험 목록</a></header>
  <Picker key={`${a}-${b}`} a={a} b={b} records={catalog.data?.records||[]}/><LoadState loading={result.loading} error={result.error} retry={result.reload}>두 실험을 비교하는 중입니다.</LoadState>
  {!a&&!b&&<section className="panel compare-empty"><div className="compare-empty-symbol" aria-hidden="true"><i/><i/></div><h2>어떤 변경이 효과가 있었나요?</h2><p>위에서 기준 실험과 비교할 실험을 선택하세요.<br/>파싱·청킹·검색 조건과 문항별 결과를 함께 비교합니다.</p></section>}
  {data&&<div className="evidence-stack"><div className="comparison-records">{[['A','기준 실험',data.a],['B','비교 실험',data.b]].map(([letter,label,r])=><article className="panel" key={letter}><span className="compare-letter">{letter}</span><div><p className="eyebrow">{label}</p><h2><a href={recordHref(r.record_id)}>{r.title}</a></h2><p>{r.dataset_name||'분석 보고서'}</p></div></article>)}</div>{data.dataset_comparison==='unknown'?<p className="notice">질문셋 버전 정보가 없어 동일한 문항 구성인지 확인할 수 없습니다.</p>:!data.same_dataset&&<p className="notice">서로 다른 데이터셋의 기록입니다. 점수 차이는 동일한 문항에 대한 비교가 아닐 수 있습니다.</p>}<MetricComparison metrics={data.metrics}/><SettingsComparison diff={data.config} available={data.config_available} a={a} b={b}/><div ref={sectionRef}>{pages.error&&<LoadState error={pages.error} retry={pages.reload}/>}<ChangedQuestions questions={questions||data.questions} a={a} b={b} offset={offset} onPage={next=>setPage({key:pageKey,offset:next})} search={search} loading={pages.loading||visiblePair!==pairKey}/></div></div>}
 </section>;
}
