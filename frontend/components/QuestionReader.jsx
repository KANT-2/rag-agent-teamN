import { useEffect, useRef } from "react";
import { chunkHref, recordTabHref, setRouteParams } from "../lib/router.js";
import { useReplayContent } from "../lib/hooks.js";
import { DocumentText } from "./ResultData.jsx";
import { ReaderToolbar } from "./SourceReader.jsx";
import { Pager } from "./Pager.jsx";
import { Field, Select } from "./form.jsx";
import { Empty, LoadState, Panel, SectionHeading, TabBar, Tag } from "./ui.jsx";
import { FriendlyError } from "./FriendlyError.jsx";

import { pageAt as questionPageAt, questionFilter, resetQuestion, resetFlow, stageBandLabel } from "../lib/question-filters.js";
import { modes, valueLabel } from "./ChartPrimitives.jsx";
import { flowLabel, reasonLabel } from "../lib/labels.js";
import { QuestionFlow } from "./PipelineCharts.jsx";

const PAGE_SIZE = 10;
export { questionPageAt };
const rankOf = (source, i) => Number(source.rank) || i + 1;
function positive(value) {
  const n = Number(value);
  return Number.isSafeInteger(n) && n > 0 ? n : 1;
}

export function AnswerGrade({ row }) {
  const correct = row.answer_correct;
  return <span className="answer-grade"><Tag tone={correct === true ? "ok" : correct === false ? "err" : "neutral"}>
    {correct == null ? "채점 미기록" : correct ? "정답" : "오답"}</Tag>
    {row.grading_reason && <span>{row.grading_reason}</span>}</span>;
}

function QuestionSources({ sources, source, rank, id }) {
  if (!source) return <Empty>저장된 검색 근거가 없습니다.</Empty>;
  const pages = source.pdf_pages?.length ? source.pdf_pages : [source.pdf_page].filter(Boolean);
  return <div className="question-source-reader"><div className="source-detail"><div className="section-heading">
    <div><h4>{rank}위 · {source.section_title || source.source_file}</h4>
      <p className="evidence-source">{source.source_file}{pages.length > 0 && " · PDF "+pages.join(", ")+"쪽"}
        {source.score != null && " · 점수 "+Number(source.score).toFixed(4)}</p></div>
    {source.chunk_id && <a className="text-action evidence-chunk-link" href={chunkHref(id,source.chunk_id,pages[0])}>청크와 출처 보기 →</a>}
  </div><div className="source-body reader-scroll" key={rank}><DocumentText text={source.text || "청크와 출처에서 근거 본문을 확인할 수 있습니다."}/></div></div>
    <Field label={`검색 근거 순위 · 전체 ${sources.length}개`}><Select value={rank} onChange={e=>setRouteParams({rank:e.target.value})}>
      {sources.map((r,i)=><option key={i} value={rankOf(r,i)}>{rankOf(r,i)}위 · {r.source_file || "문서 정보 없음"} · PDF {(r.pdf_pages || [r.pdf_page]).filter(Boolean).join(", ")}쪽</option>)}
    </Select></Field>
  </div>;
}

export function CitedAnswer({ id, row, sourceOffset }) {
  const labels = row.citation_labels || {}, sources = row.retrieved || [];
  const chunks = new Set([...Object.values(labels), ...sources.map(r=>r.chunk_id)].filter(Boolean));
  function links(text) {
    const words = text.split(/[^\w.-]+/).map(word=>word.replace(/\.$/,""));
    const chunk = words.find(word=>chunks.has(word));
    if (chunk) {
      const page = Number(text.match(/PDF\s*(\d+)/i)?.[1]) || sources.find(r=>r.chunk_id===chunk)?.pdf_pages?.[0];
      return <a href={chunkHref(id,chunk,page)}>{text}</a>;
    }
    const file = sources.find(source=>source.source_file && text.includes(source.source_file))?.source_file;
    const pdfPage = Number(text.match(/PDF\s*(\d+)\s*쪽/i)?.[1]);
    if (file && pdfPage) return <a href={recordTabHref(id,"documents",{document:file,page:pdfPage,parseView:null,pageSearch:null})}>{text}</a>;
    return text.split(/(\[C\d+\])/g).map((part,i)=>{
      const key = labels[part.slice(1,-1)];
      if (!part.startsWith("[") || !key) return part;
      const index = sources.findIndex(r=>r.chunk_id === key);
      const href = index < 0 ? chunkHref(id,key) : recordTabHref(id,"questions",{
        questionId:row.question_id, questionRepeat:row.repeat || 0, answerView:"sources", rank:rankOf(sources[index],index),
        ...(sourceOffset != null && {questionPage:questionPageAt(sourceOffset)})});
      return <a key={i} href={href}>{part}</a>;
    });
  }
  return <DocumentText text={row.answer} renderInline={links}/>;
}

export function Questions({id,generated,params,active,baseline}) {
  const query = params.get("questionSearch") ?? params.get("q") ?? "";
  const page = positive(params.get("questionPage")), offset = (page-1)*PAGE_SIZE;
  const reader = useRef(null), listPanel=useRef(null), filter=questionFilter(params);
  const selection={...filter,baseline:filter.facet?.endsWith("_change")?baseline:undefined};
  const list = useReplayContent(id,"questions",{q:query,offset,limit:PAGE_SIZE,summary_only:true,...selection});
  const rows = list.data?.items || [], total = list.data?.total;
  const questionId = params.get("questionId"), repeat = Number(params.get("questionRepeat")||0);
  const match = rows.findIndex(r=>r.question_id === questionId && Number(r.repeat||0) === repeat);
  const index = Math.max(0, match);
  const locate = !!(active && questionId && !query && !filter.facet && rows.length && match < 0);
  const location = useReplayContent(id,"questions",{question_id:questionId,repeat,summary_only:true},{enabled:locate});
  const summary = rows[index];
  const detailQuery=summary?.question_id ? {question_id:summary.question_id, repeat:summary.repeat||0} : {q:query,offset:offset+index,...selection};
  const detail = useReplayContent(id,"questions",{...detailQuery,complete:true},{enabled:!!summary && !locate});
  const question = detail.data?.items?.[0], tab = params.get("answerView") || "sources";
  const sources = question?.retrieved || [], selected = Math.max(0,sources.findIndex((r,i)=>rankOf(r,i) === positive(params.get("rank"))));
  const choosePage = next => setRouteParams({questionPage:next/PAGE_SIZE+1,reading:null,questionId:null,questionRepeat:null,rank:null});
  useEffect(()=>{
    if(!active || total == null) return;
    if (locate) {
      if (location.loading) return;
      if (location.data?.source_offset != null && questionPageAt(location.data.source_offset) !== page) {
        setRouteParams({questionPage:questionPageAt(location.data.source_offset)});
        return;
      }
    }
    if (offset && offset >= total) {choosePage(Math.floor(Math.max(0,total-1)/PAGE_SIZE)*PAGE_SIZE); return;}
    if(summary?.question_id && (summary.question_id !== params.get("questionId") || Number(summary.repeat||0)!==Number(params.get("questionRepeat")||0)))
      setRouteParams({questionId:summary.question_id,questionRepeat:summary.repeat||0});
  },[active,total,offset,summary,params,locate,location.loading,location.data,page]);
  const reading=params.get("reading")==="question", readingList=params.get("reading")==="list";
  useEffect(()=>{
    if(active && readingList && total!=null && listPanel.current) {
      listPanel.current.focus({preventScroll:true});listPanel.current.scrollIntoView({block:"start"});
    }
  },[active,readingList,total,filter.facet,filter.value,filter.path]);
  useEffect(()=>{
    if(active && reading && question?.question_id===questionId && reader.current) {
      reader.current.focus({preventScroll:true}); reader.current.scrollIntoView({block:"start"});
    }
  },[active,reading,question?.question_id,questionId,repeat]);
  const flowLabels = {retained:"정답 근거 잔존", stage_loss:"이 단계에서 탈락",
    loss:"이 단계에서 탈락 · "+reasonLabel(filter.value || "")};
  const filterLabel=filter.path ? flowLabel(filter.path)+" · "+(flowLabels[filter.facet] || stageBandLabel(filter.value)) :
    modes[filter.facet]?.[0]+" · "+valueLabel(filter.facet,filter.value);
  const options = [["sources",`검색 근거 ${sources.length}개`],...(question?.answer?[["answer","생성 답변"]]:[]),
    ...(question?.reference_answer?[["reference","참고 답변"]]:[])];
  const view = options.some(([v])=>v===tab) ? tab : "sources";
  return <Panel ref={listPanel} tabIndex={-1} className="question-results-panel"><SectionHeading title="문항별 결과" description={generated?"문항을 고르면 저장된 판정과 채점 사유, 답변과 검색 근거를 확인할 수 있습니다.":"답변 생성을 생략한 검색 평가입니다. 문항을 골라 검색 근거를 확인하세요."}/>
    {filter.facet && <div className="viz-filter-note"><strong>{filterLabel}</strong>
      <button type="button" className="text-action" onClick={()=>setRouteParams({...resetFlow,...resetQuestion,mapValue:null,answerTransition:null,reading:null})}>필터 해제</button></div>}
    <ReaderToolbar active={active} count={(total??0).toLocaleString("ko")+"문항"} search={{label:"문항 검색",placeholder:"질문 또는 문항 ID 검색",value:query,
      onChange:questionSearch=>setRouteParams({questionSearch,q:null,questionPage:1,questionId:null,questionRepeat:null,rank:null})}}/>
    <LoadState {...list} retry={list.reload}>문항 목록을 읽는 중입니다.</LoadState>
    {summary && <div className="content-split question-split"><div className="item-list" aria-label="문항 목록">{rows.map((r,i)=>
      <button type="button" key={r.run_id||r.question_id+"-"+r.repeat} className="item-option" aria-pressed={i===index} onClick={()=>{
        setRouteParams({questionId:r.question_id,questionRepeat:r.repeat||0,rank:null,reading:null});
        if(matchMedia("(max-width: 48em)").matches) requestAnimationFrame(()=>document.querySelector(".question-reader")?.scrollIntoView({block:"start"}));
      }}><code className="item-eyebrow">{r.question_id}</code><strong>{r.question}</strong>
        {(generated||r.answer_correct!=null||r.grading_reason) && <AnswerGrade row={r}/>}
        <small>{r.error ? "실행 오류" : r.first_gold_rank ? `첫 정답 근거 ${r.first_gold_rank}위` : r.has_gold ? "정답 근거를 찾지 못함" : "검색 결과 저장"}</small></button>)}</div>
      <article ref={reader} tabIndex={-1} className="selected-content question-reader"><code className="eyebrow">{summary.question_id}</code><h3>{summary.question}</h3>
        <LoadState {...detail} retry={detail.reload}>선택한 문항의 근거와 답변을 읽는 중입니다.</LoadState>
        {question && <>{question.error && <FriendlyError><p>{question.error}</p></FriendlyError>}
          <QuestionFlow id={id} question={question.question_id} repeat={question.repeat || 0}/>
          <TabBar label="문항 결과 종류" value={view} options={options} onChange={answerView=>setRouteParams({answerView})}/>
          {view==="answer" ? <><AnswerGrade row={question}/><div className="reader-scroll"><CitedAnswer id={id} row={question}/></div></> :
            view==="reference" ? <div className="reader-scroll"><DocumentText text={question.reference_answer}/></div> :
            <QuestionSources id={id} sources={sources} source={sources[selected]} rank={sources[selected] && rankOf(sources[selected],selected)}/>}
          <a className="text-action question-stage-link" href={recordTabHref(id,"stages",{stageSearch:summary.question_id,stagePath:null,stageRow:null,stageView:null,stageReading:null})}>이 문항의 단계별 입출력 보기 →</a>
        </>}
      </article></div>}
    {total===0 && <Empty>검색 조건에 맞는 문항이 없습니다.</Empty>}
    <Pager offset={offset} total={total} limit={PAGE_SIZE} onChange={choosePage}/>
  </Panel>;
}
