import { useEffect, useRef, useState } from "react";
import { Field, Select, TextInput } from "../components/form.jsx";
import { Button, Empty, LoadState, Loading, PageHeader, Panel, SectionHeading, TabBar, Table, Tag } from "../components/ui.jsx";
import { MetricLabel } from "../components/MetricLabel.jsx";
import { deltaDirection, fmtDelta, fmtMetric, formatValue } from "../lib/format.js";
import { fieldLabel, METRICS } from "../lib/labels.js";
import { AnswerComparison } from "../components/AnswerComparison.jsx";
import { ConditionDiff } from "../components/ConditionDiff.jsx";
import { PairedExplorer } from "../components/AnalysisReports.jsx";
import { Pager } from "../components/Pager.jsx";
import { Modal } from "../components/Modal.jsx";
import { useSearchQuery } from "../lib/search.js";
import { api } from "../lib/api.js";
import { useAsync, useReplayContent } from "../lib/hooks.js";
import { recordHref, volatileMetric } from "../lib/records.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";

import { QuestionMap } from "../components/QuestionMap.jsx";
import { valueLabel } from "../components/ChartPrimitives.jsx";
import { inRankCell, mapParams, questionFilter } from "../lib/question-filters.js";

function Picker({a,b,records}) {
 const [left,setLeft]=useState(a||''),[right,setRight]=useState(b||'');
 const input=(value,onChange,label)=> <Field label={label}><Select value={value} onChange={e=>onChange(e.target.value)}><option value="">실험을 선택하세요</option>{value&&!records.some(r=>r.record_id===value)&&<option value={value}>선택한 실험</option>}{records.map(r=><option value={r.record_id} key={r.record_id}>{r.title}</option>)}</Select></Field>;
 return <Panel as="form" className="compare-picker" onSubmit={e=>{e.preventDefault();setRouteParams({a:left,b:right,compareQuestion:null,compareRepeat:null,answerTransition:null,mapMode:null,mapValue:null,rankFrom:null,rankTo:null});}}>{input(left,setLeft,'A · 기준 실험')}<div className="compare-versus">VS</div>{input(right,setRight,'B · 비교할 실험')}<Button type="submit" variant="primary" disabled={!left||!right||left===right}>결과 비교</Button>{left&&right&&left===right&&<p className="comparison-hint" role="status">서로 다른 실험 두 개를 선택하세요.</p>}</Panel>;
}
function MetricComparison({metrics}) {
 const [all,setAll]=useState(false);
 const primary = METRICS.map(metric => metric.key).filter(key => metrics[key]?.delta != null);
 const completeKeys = [...primary, ...Object.keys(metrics).filter(key =>
   !METRICS.some(metric => metric.key === key) && metrics[key].delta !== null && !volatileMetric(key))];
 const keys=all?completeKeys:primary.length?primary:completeKeys.slice(0,6);
 return <Panel><SectionHeading title="결과 지표" description="A와 B의 측정값과 차이를 비교합니다."/>{keys.length?<Table className="metric-comparison-table"><thead><tr><th>지표</th><th className="num">A · 기준</th><th className="num">B · 비교</th><th className="num">변화</th></tr></thead><tbody>{keys.map(key=>{const d=metrics[key],direction=deltaDirection(key,d.delta);return <tr key={key}><th><MetricLabel metric={key} label={METRICS.find(m=>m.key===key)?.label||fieldLabel(key)}/></th><td className="num">{fmtMetric(key,d.a)}</td><td className="num">{fmtMetric(key,d.b)}</td><td className={direction ? `num delta-${direction}` : 'num'}>{d.delta==null?'비교 불가':fmtDelta(key,d.delta)}</td></tr>;})}</tbody></Table>:<Empty><strong>함께 비교할 수 있는 측정 지표가 없습니다.</strong><p>아래 설정 차이와 첨부된 분석 자료를 확인하세요.</p></Empty>}{completeKeys.length>keys.length||all?<Button size="small" className="comparison-extra-metrics" type="button" aria-pressed={all} onClick={()=>setAll(!all)}>{all?'주요 지표만 보기':`전체 지표 ${completeKeys.length}개 보기`}</Button>:null}</Panel>;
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
 return <Panel className="settings-comparison" id="comparison-settings"><SectionHeading title="달라진 실험 조건" description="단계별로 달라진 값만 나란히 표시합니다."><a className="text-action" href="#comparison-questions">문항별 변화로 이동 ↓</a><Tag>{rows.length}개</Tag></SectionHeading>{available&&(available.a===false||available.b===false)?<p className="notice">{available.a===false&&available.b===false?'두 실험 모두':available.a===false?'기준 실험에':'비교 실험에'} 실행 설정이 기록되어 있지 않아 같은 조건인지 확인할 수 없습니다.</p>:rows.length?<Table className="condition-comparison-table"><thead><tr><th>단계 · 조건</th><th>기준 실험</th><th>비교 실험</th></tr></thead><tbody>{rows.map(([path,[left,right]])=>{const [stage,label]=conditionName(path);return <tr key={path}><th scope="row" title={path}><span>{stage}</span><strong>{label}</strong></th>{typeof left==="string" && typeof right==="string" && !path.includes("content_ref")?<td className="diff-cell" colSpan={2}><ConditionDiff before={left} after={right} pattern={path.endsWith(".pattern")}/></td>:<><td data-label="기준 실험"><ConditionValue value={left} path={path} id={a}/></td><td data-label="비교 실험"><ConditionValue value={right} path={path} id={b}/></td></>}</tr>;})}</tbody></Table>:<p className="muted">{available?.a&&available?.b?'기록된 실행 설정의 값이 같습니다.':'비교할 실행 설정 차이가 기록되어 있지 않습니다.'}</p>}</Panel>;
}
function ReportComparison({data}) {
 const source = [data.b,data.a].find(side=>side.paired_material);
 const reports = source || [data.b,data.a].find(side=>side.has_reports);
 const parentReport = data.a.category === "web_experiment_published";
 return <Panel id="comparison-questions"><SectionHeading title="공통 평가 문항 0개" description={parentReport ?
   "기준 기록은 분석 보고서이며 개별 실행 결과가 없습니다. 두 기록의 문항을 직접 대조할 수 없습니다." :
   "두 기록에 같은 문항 ID와 반복 회차의 평가 결과가 없습니다."}/>
   <p>기준에만 있는 문항 {data.questions.counts.only_a}개 · 비교에만 있는 문항 {data.questions.counts.only_b}개</p>
   {reports && <Button href={href("records",{id:reports.record_id,tab:"reports",material:reports.paired_material})}>{source?"문항별 전후 분석 자료 열기":"기록된 분석 자료 열기"}</Button>}
   {source && <><h3>기록에 저장된 근거 전후 비교</h3><PairedExplorer id={source.record_id} path={source.paired_material}/></>}
   <a className="text-action" href="#comparison-settings">설정 차이로 이동</a>
 </Panel>;
}
function ChangedQuestions({questions,offset,onPage,search,loading,transition,onTransition,filter,rankFrom,rankTo}) {
 const {counts,changes}=questions;
 const onDetail=row=>setRouteParams({compareQuestion:row.question_id,compareRepeat:row.repeat});
 const list=useRef(null);
 const cell=rankFrom && rankTo && `기준 ${valueLabel("rank_band",rankFrom)} → 비교 ${valueLabel("rank_band",rankTo)}`;
 useEffect(()=>{if(cell){list.current?.focus({preventScroll:true});list.current?.scrollIntoView({block:"start"});}},[cell]);
 const labels=[filter.value && valueLabel(filter.facet,filter.value),cell].filter(Boolean);
 const filtered=labels.length ? [...labels,questions.total+"문항"].join(" · ") : null;
 const rank=(change,i)=>change.has_gold?.[i]===false?'평가 없음':change.first_gold_rank[i]?`${change.first_gold_rank[i]}위`:'없음';
 return <Panel ref={list} tabIndex={-1} className="changed-questions" id="comparison-questions"><SectionHeading title="문항별 변화" description={filtered || <>공통 {questions.common??'—'}문항 중 결과가 달라진 {questions.all_changes??questions.total??changes.length}문항입니다.</>}>{cell && <Button size="small" onClick={()=>setRouteParams({rankFrom:null,rankTo:null})}>순위 구간 선택 해제</Button>}<a className="text-action" href="#comparison-settings">설정 차이로 이동 ↑</a></SectionHeading><div className="comparison-counts">{[['검색 개선',counts.improved,'positive'],['검색 저하',counts.regressed,'negative'],['검색 순서 변경',counts.retrieval_changed],['답변 변경',counts.answer_changed]].map(([label,n,tone])=><div key={label}><span>{label}</span><strong className={tone||''}>{n}</strong></div>)}</div><p className="proof-caption">검색 개선·저하는 첫 정답 근거가 나온 순위의 변화입니다. 생성 답변의 정답 판정과 별개입니다.</p><TabBar label="답변 정오 변화" value={cell || (filter.facet && filter.facet!=="answer_change") ? null : transition} onChange={onTransition} options={[["","전체 변화",questions.all_changes],["corrected","오답→정답 (교정)",counts.corrected],["answer_regressed","정답→오답 (회귀)",counts.answer_regressed]]}/><div className="search-control"><TextInput type="search" aria-label="비교 문항 검색" placeholder="질문 또는 문항 ID 검색" {...search.bind}/></div>{loading&&changes.length>0&&<Loading>선택한 문항 페이지를 읽는 중입니다.</Loading>}
 {changes.length?<><Table className="question-change-table" busy={loading}><thead><tr><th>문항</th><th className="num">기준 정답 순위</th><th className="num">비교 정답 순위</th><th>변화 · 상세</th></tr></thead><tbody>{changes.map(change=><tr key={`${change.question_id}-${change.repeat}`}><td><span className="comparison-question-text" title={change.question}>{change.question}</span></td><td className="num" data-label="기준 정답 순위">{rank(change,0)}</td><td className="num" data-label="비교 정답 순위">{rank(change,1)}</td><td><div className="question-change-actions">{change.answer_transition && <Tag tone={change.answer_transition==="corrected"?"ok":"err"}>{change.answer_transition==="corrected"?"교정":"회귀"}</Tag>}{change.direction==='improved'?<Tag tone="ok">개선</Tag>:change.direction==='regressed'?<Tag tone="err">저하</Tag>:change.answer_changed||change.retrieval_changed?<Tag>{change.answer_changed?'답변 변경':'검색 변경'}</Tag>:null}<button type="button" className="text-action" onClick={()=>onDetail(change)} aria-label={`문항 상세 · ${change.question}`}>상세</button></div></td></tr>)}</tbody></Table><Pager offset={questions.offset??offset} total={questions.total??changes.length} limit={20} onChange={onPage}/></>:loading?<Loading>문항별 변화 페이지를 읽고 있습니다.</Loading>:<Empty><strong>{search.query||transition?'검색 조건에 맞는 변경 문항이 없습니다.':'공통 문항에서 달라진 결과가 없습니다.'}</strong>{(counts.only_a>0||counts.only_b>0)&&<p>기준에만 있는 문항 {counts.only_a}개 · 비교에만 있는 문항 {counts.only_b}개</p>}</Empty>}
 </Panel>;
}
export function Compare({active}) {
 const {params}=useRoute(),a=params.get('a'),b=params.get('b');
 const filter=questionFilter(params),transition=params.get("answerTransition") || "";
 const rankFrom=params.get("rankFrom"),rankTo=params.get("rankTo"),cell=Boolean(rankFrom && rankTo);
 const ordinary=!cell && (!filter.value || ["corrected","answer_regressed"].includes(transition));
 const setTransition=v=>setRouteParams(mapParams("answer_change",v));
 const qid=params.get("compareQuestion"),repeat=Number(params.get("compareRepeat") || 0);
 const projection=useReplayContent(b,"question_map",{baseline:a},{enabled:!!(active&&a&&b&&(!ordinary||qid))});
 const detail=qid && (projection.data?.items.find(r=>r.common && r.question_id===qid && r.repeat===repeat)
   || {question_id:qid,repeat});
 const search=useSearchQuery(),pageKey=`${a}|${b}|${search.query}|${filter.facet}|${filter.value}|${rankFrom}|${rankTo}`,pairKey=`${a}|${b}`;
 useEffect(()=>{if(cell)search.clear();},[cell,rankFrom,rankTo,search.clear]);
 const sectionRef=useRef(null),[visiblePair,setVisiblePair]=useState('');
 const [page,setPage]=useState({key:'',offset:0}),offset=page.key===pageKey?page.offset:0;
 const catalog=useAsync(signal=>api('/replays',{signal,query:{scope:'experiments',limit:200,compact:true}}),[],{enabled:active});
 const result=useAsync(signal=>api('/replays/compare',{signal,query:{a,b,limit:20,summary_only:true,include_judgements:true}}),[a,b],{enabled:!!(active&&a&&b),keep:true});
 const data=result.data?.a?.record_id===a&&result.data?.b?.record_id===b?result.data:undefined;
 const pages=useAsync(signal=>api('/replays/compare',{signal,query:{a,b,offset,limit:20,q:search.query,questions_only:true,include_judgements:true,answer_transition:transition}}),[a,b,offset,search.query,transition],{enabled:!!(active&&ordinary&&a&&b&&visiblePair===pairKey&&data?.questions.common>0),keep:false});
 let questions=pages.data?.a?.record_id===a&&pages.data?.b?.record_id===b?pages.data.questions:data?.questions;
 if(!ordinary && data) {
   const needle=search.query.toLocaleLowerCase();
   const matching=(projection.data?.items || []).filter(r=>r.common && (!filter.value || r[filter.facet]===filter.value) &&
     (!cell || inRankCell(r,rankFrom,rankTo)) &&
     (!needle || (r.question_id+" "+r.question).toLocaleLowerCase().includes(needle)));
   questions={...data.questions,total:matching.length,offset,changes:matching.slice(offset,offset+20).map(r=>({
     ...r,first_gold_rank:[r.before_rank,r.rank],has_gold:[r.rank_change!=="unknown",r.rank_band!=="unknown"],
     direction:r.rank_change,answer_transition:["corrected","answer_regressed"].includes(r.answer_change)?r.answer_change:null}))};
 }
 useEffect(()=>{if(!data||!sectionRef.current)return;const observer=new IntersectionObserver(entries=>{if(entries.some(entry=>entry.isIntersecting))setVisiblePair(pairKey);},{rootMargin:'200px'});observer.observe(sectionRef.current);return()=>observer.disconnect();},[pairKey,Boolean(data)]);
 return <section id="view-compare" className="view-section lab-page compare-page"><PageHeader
    back={{ label: "실험 목록", href: href("records") }}
    eyebrow="COMPARISON"
    title="실험 비교"
    description="조건과 결과를 나란히 놓고, 개선된 문항과 달라진 근거를 확인합니다."
  />
  <Picker key={`${a}-${b}`} a={a} b={b} records={catalog.data?.records||[]}/><LoadState loading={result.loading} error={result.error} retry={result.reload}>두 실험을 비교하는 중입니다.</LoadState>
  {!a&&!b&&<Panel className="compare-empty"><Empty><div className="compare-empty-symbol" aria-hidden="true"><i/><i/></div><h2>어떤 변경이 효과가 있었나요?</h2><p>위에서 기준 실험과 비교할 실험을 선택하세요.<br/>파싱·청킹·검색 조건과 문항별 결과를 함께 비교합니다.</p></Empty></Panel>}
  {data&&<div className="evidence-stack"><div className="comparison-records">{[['A','기준 실험',data.a],['B','비교 실험',data.b]].map(([letter,label,r])=><Panel as="article" key={letter}><span className="compare-letter">{letter}</span><div><p className="eyebrow">{label}</p><h2><a href={recordHref(r.record_id)}>{r.title}</a></h2><p>{r.dataset_name||'분석 보고서'}</p></div></Panel>)}</div>{data.dataset_comparison==='unknown'?<p className="notice">질문셋 버전 정보가 없어 동일한 문항 구성인지 확인할 수 없습니다.</p>:!data.same_dataset&&<p className="notice">서로 다른 데이터셋의 기록입니다. 점수 차이는 동일한 문항에 대한 비교가 아닐 수 있습니다.</p>}{data.questions.common===0 && <ReportComparison data={data}/>}{data.questions.common>0 && <QuestionMap id={b} baseline={a} params={params} compare/>}<MetricComparison metrics={data.metrics}/><SettingsComparison diff={data.config} available={data.config_available} a={a} b={b}/>{data.questions.common>0&&<div ref={sectionRef}>{pages.error&&<LoadState error={pages.error} retry={pages.reload}/>}<ChangedQuestions questions={questions||data.questions} a={a} b={b} offset={offset} onPage={next=>setPage({key:pageKey,offset:next})} search={search} transition={transition} onTransition={setTransition} filter={filter} rankFrom={rankFrom} rankTo={rankTo} loading={ordinary?(pages.loading||visiblePair!==pairKey):projection.loading}/></div>}</div>}
 <Modal size="comparison" id="comparison-question" open={!!(active&&a&&b&&qid)} title="문항별 실제 근거 대조"
   onClose={()=>setRouteParams({compareQuestion:null,compareRepeat:null})}>{detail && <>
     <p className="comparison-detail-question">{detail.question}</p><p className="proof-caption">문항 <code>{qid}</code> · 반복 {repeat+1}회</p>
     <AnswerComparison a={a} b={b} change={detail}/></>}</Modal>
 </section>;
}
