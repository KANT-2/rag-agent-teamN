import { recordTabHref, setRouteParams } from "../lib/router.js";
import { FriendlyError } from "./FriendlyError.jsx";
import {AnalysisReport,StudyOverview,MaterialReader,PairedExplorer} from './AnalysisReports.jsx';
import {StageEvidence} from './StageEvidence.jsx';
import {QuestionFlow} from './PipelineCharts.jsx';
import { useEffect, useRef, useState } from "react";
import { useReplayContent } from "../lib/hooks.js";
import { useRoutedSearch, useSearchQuery } from "../lib/search.js";
import { durationLabel } from "../lib/format.js";
import { Button, Empty, LoadState, Panel, SectionHeading, TabBar, Tag } from "./ui.jsx";
import { Field, Select, TextInput } from "./form.jsx";
import { Pager } from "./Pager.jsx";
import { fieldLabel, stageLabel, JOB_STATUS_LABELS, JOB_STATUS_TONES } from "../lib/labels.js";
import { DocumentText, StructuredData } from "./ResultData.jsx";

const revealReader = selector => {if(matchMedia('(max-width:760px)').matches)requestAnimationFrame(()=>document.querySelector(selector)?.scrollIntoView({block:'start',behavior:'smooth'}));};
const pathOf = (id,path) => `/api/replays/${encodeURIComponent(id)}/files/${path}`;
const stageStatus = value => value === 'ok' ? 'done' : value;
const stageStatusLabel = value => JOB_STATUS_LABELS[stageStatus(value)] || value;

export function Stages({id,info={},params,active}) {
 const io=useRef(null);
 const query=params.get('stageSearch')??params.get('q')??'';
 const path=params.get('stagePath') || (query?'stages/dense_retrieval.jsonl':'');
 const search=useRoutedSearch(query,stageSearch=>setRouteParams({stageSearch,q:null,stageRow:null,stagePath:path,stageReading:null}),active);
 const position=Math.max(0,Number(params.get('stageRow')) || 0), offset=Math.floor(position/10)*10, selected=position-offset;
 const tab=['input','output','config'].includes(params.get('stageView'))?params.get('stageView'):'input';
 const setTab=stageView=>setRouteParams({stageView});
 const data=useReplayContent(id,'stages',{path,offset,limit:10,q:query,summary_only:true});
 const result=data.data,rows=result?.items||[],summaryRow=rows[Math.min(selected,rows.length-1)];
 const full=useReplayContent(id,'stages',{path:result?.path||path,offset:offset+Math.max(0,Math.min(selected,rows.length-1)),limit:1,q:query,complete:true},{enabled:!!result?.path&&rows.length>0});
 const row=full.data?.items?.[0]||summaryRow;
 const reading=params.get("stageReading")==="io";
 useEffect(()=>{
   if(reading && full.data && io.current) {
     io.current.focus({preventScroll:true});io.current.scrollIntoView({block:"center"});
   }
 },[reading,full.data,tab]);
 const choosePath=stagePath=>setRouteParams({stagePath,stageRow:null,stageReading:null,stageChunk:null,stageGroup:null});
 const name=row=>row.question||row.input?.question||stageLabel(row.stage||row.operator||path||result?.path||'');
 const stageName=(row?.stage||row?.operator||result?.path||'').toLowerCase();
 const fullTarget=/pars/.test(stageName)?['documents','전체 파싱 페이지 보기']:/embedd|vector_index/.test(stageName)?['vectors','저장된 전체 벡터 보기']:/chunk|index_text/.test(stageName)?['chunks','생성된 전체 청크 보기']:row?.question_id?['questions','이 문항의 검색 근거 보기']:null;
 return <Panel className="stage-reader-panel"><SectionHeading title="단계별 입출력" description="실행 단계와 항목을 선택하고, 입력·출력·설정을 나눠 확인합니다."/>
  <div className="evidence-toolbar"><Field label="실행 단계"><Select value={result?.path||path} onChange={e=>choosePath(e.target.value)}>{(result?.choices||[]).map(c=><option key={c.path} value={c.path}>{stageLabel(c.path)} · {c.rows.toLocaleString('ko')}건</option>)}</Select></Field><Field label="문항 찾기"><TextInput type="search" {...search} placeholder="문항 ID 또는 내용"/></Field></div>
  <LoadState loading={data.loading} error={data.error} retry={data.reload}>실행 과정을 불러오는 중입니다.</LoadState>
  {row?<div className="content-split stage-reader"><div className="item-list" aria-label="단계 실행 목록">{rows.map((r,i)=><button type="button" key={offset+i} className="item-option" aria-pressed={selected===i} onClick={()=>{setRouteParams({stageRow:offset+i,stageChunk:null,stageGroup:null,stageReading:null});revealReader('.stage-reader .selected-content');}}><span className="item-eyebrow">{r.question_id ? <code>{r.question_id}</code> : `실행 ${offset+i+1}`} · {stageStatusLabel(r.status)}</span><strong>{name(r)}</strong><small>{r.duration_ms!=null?durationLabel(r.duration_ms):stageLabel(r.operator||'')}</small></button>)}</div>
   <article className="selected-content"><div className="selected-content-heading"><h3>{name(row)}</h3>{row.duration_ms != null
      ? <Tag>{durationLabel(row.duration_ms)}</Tag>
      : row.status && <Tag tone={JOB_STATUS_TONES[stageStatus(row.status)]}>{stageStatusLabel(row.status)}</Tag>}</div>{row.error&&<FriendlyError><p>{row.error}</p></FriendlyError>}
    {row.question_id && <QuestionFlow id={id} question={row.question_id} repeat={row.repeat||0}/>}
    <TabBar label="단계 데이터 종류" value={tab} onChange={setTab}
    options={[['input','입력'],['output','출력'],['config','설정']]}/>
    <section ref={io} tabIndex={-1} className="stage-data reader-scroll" aria-busy={full.loading} aria-label={{input:'실제 입력',output:'실제 출력',config:'실행 설정'}[tab]} key={`${offset}-${selected}-${tab}`}><h4 className="sr-only">{{input:'입력',output:'출력',config:'설정'}[tab]}</h4><LoadState loading={full.loading} error={full.error} retry={full.reload}>선택한 실행의 전체 입출력을 읽는 중입니다.</LoadState>{!full.loading&&!full.error&&<StageEvidence key={JSON.stringify([params.get("stageChunk"),params.get("stageGroup")])} row={row} tab={tab} id={id} info={info}
      initialChunk={params.get("stageChunk")} initialGroup={params.get("stageGroup")}/>}</section>{fullTarget&&<a className="text-action question-stage-link" href={recordTabHref(id,fullTarget[0],fullTarget[0]==="questions" && row.question_id && new URLSearchParams(location.search).get("questionId")!==row.question_id ? {questionSearch:row.question_id,questionId:row.question_id,questionPage:1,rank:null} : {})}>{fullTarget[1]} →</a>}
   </article></div>:!data.loading&&!data.error&&<Empty>선택한 조건의 단계 실행이 없습니다.</Empty>}
  <Pager offset={offset} total={result?.total} limit={10} onChange={v=>setRouteParams({stageRow:v})}/>
 </Panel>;
}

export function Reports({id,info={},initialPath=''}) {
 const [path,setPath]=useState(initialPath),[node,setNode]=useState([]),[category,setCategory]=useState(''),[fullText,setFullText]=useState(false);
 const fileSearch=useSearchQuery(),rowSearch=useSearchQuery();
 const [page,setPage]=useState({offset:0,query:''}),offset=page.query===rowSearch.query?page.offset:0;
 const setOffset=next=>setPage({offset:next,query:rowSearch.query});
 const independent=info.category==='web_experiment_published';
 const navigation=useRef({id,catalog:[],study:null});
 if(navigation.current.id!==id)navigation.current={id,catalog:[],study:null};
 const query = {
   summary_only: independent && path ? true : undefined, include_catalog: independent && path && navigation.current.catalog.length ? false : undefined,
   path, offset, limit: 20, q: rowSearch.query, node: node.length ? JSON.stringify(node) : '', complete: fullText || undefined,
 };
 const paired = Boolean(path && path === info.paired_material);
 const data = useReplayContent(id, 'reports', query, { keep: true, enabled: !paired || !navigation.current.catalog.length });
 const result = data.data;
 if(result?.choices)navigation.current.catalog=result.choices;
 if(result?.study)navigation.current.study=result.study;
 const catalog=navigation.current.catalog,study=navigation.current.study;
 const filtered=catalog.filter(choice=>(!category||choice.category===category)&&(!fileSearch.query||`${choice.label} ${choice.path}`.toLocaleLowerCase('ko').includes(fileSearch.query.toLocaleLowerCase('ko'))));
 const showMaterial = !independent || !path || filtered.some(choice=>choice.path===path);
 const choose=next=>{setFullText(false);setPath(next);setOffset(0);setNode([]);rowSearch.clear();};
 const goNode=next=>{setFullText(false);setNode(next);setOffset(0);rowSearch.clear();};
 const materialView=result?.kind?.startsWith('material_')||independent&&Array.isArray(result?.items);
 return <Panel className="evidence-v3 analysis-report-view"><SectionHeading title="분석 자료" description={independent?'검증 목적과 기록된 결과부터 읽고, 필요한 근거 자료를 골라 확인합니다.':'비교 결과와 재현 대조 자료를 항목별로 확인합니다.'}>{showMaterial&&(path||result?.path)&&<Button href={pathOf(id,path||result.path)} download>원본 파일 받기</Button>}</SectionHeading>
 {independent?<><TabBar label="분석 자료 보기" value={Boolean(path)} onChange={detail => choose(detail ? study?.primary_path || catalog[0]?.path || '' : '')}
    options={[[false, '읽기 요약'], [true, '상세 자료']]}/>{path&&<><div className="material-catalog"><Field className="material-catalog-search" label="자료 찾기"><TextInput type="search" aria-label="자료 찾기" {...fileSearch.bind} placeholder="자료 이름 또는 파일명"/></Field><Field label="자료 종류"><Select value={category} onChange={e=>setCategory(e.target.value)}><option value="">모든 종류</option>{[...new Map(catalog.map(c=>[c.category,c.category_label])).entries()].map(([key,label])=><option key={key} value={key}>{label}</option>)}</Select></Field><Field label="분석 자료 선택"><Select aria-label="분석 자료 선택" value={filtered.some(c=>c.path===path)?path:''} onChange={e=>e.target.value&&choose(e.target.value)}><option value="">{filtered.length?`자료 선택 · ${filtered.length}개`:'검색한 자료가 없습니다'}</option>{filtered.map(choice=><option key={choice.path} value={choice.path}>{choice.label}</option>)}</Select></Field></div>{filtered.length===0&&<Empty>조건에 맞는 자료가 없습니다. <button className="text-action" type="button" onClick={()=>{fileSearch.clear();setCategory('');}}>조건 초기화</button></Empty>}{showMaterial&&<><div className="material-source-caption"><span>전체 {catalog.length}개 자료</span><code>{path.replace(/^files\//,'')}</code></div>{node.length>0&&<nav className="material-path" aria-label="분석 항목 경로"><button type="button" onClick={()=>goNode([])}>자료 처음</button>{node.map((part,i)=><button type="button" key={i} onClick={()=>goNode(node.slice(0,i+1))}>{fieldLabel(String(part))}</button>)}</nav>}{<div className="search-control"><TextInput type="search" aria-label="자료 안에서 검색" {...rowSearch.bind} placeholder="문항, 문서, 본문에서 검색"/></div>}</>}</>}</>:<TabBar label="분석 자료 선택" value={path||result?.path} onChange={choose}
    options={catalog.map(choice => [choice.path, choice.label])}/>}
 <LoadState loading={data.loading} error={data.error} retry={data.reload}>분석 결과를 읽는 중입니다.</LoadState>
 {paired?<PairedExplorer key={path} id={id} path={path}/>:showMaterial&&result&&!data.loading&&!data.error&&<div className="report-view-content" key={result.path+'-'+JSON.stringify(node)+'-'+offset}>{independent&&!path?<StudyOverview study={study||result} info={info} onOpenMaterial={choose}/>:materialView?<MaterialReader result={result} recordId={id} path={path} query={rowSearch.query} onNode={goNode} onExpand={()=>setFullText(true)}/>:<AnalysisReport result={result} id={id} info={info}/>}</div>}
 {!paired&&result?.kind!=="paired_questions"&&showMaterial&&(!independent||path)&&<Pager offset={offset} total={result?.total} onChange={setOffset}/>}</Panel>;
}
