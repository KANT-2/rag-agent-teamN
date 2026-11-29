import { useEffect } from "react";
import { chunkHref, recordTabHref, setRouteParams } from "../lib/router.js";
import { useReplayContent } from "../lib/hooks.js";
import { DocumentText } from "./ResultData.jsx";
import { ReaderToolbar } from "./SourceReader.jsx";
import { Pager } from "./Pager.jsx";
import { Field, Select } from "./form.jsx";
import { Empty, LoadState, Panel, SectionHeading, TabBar, Tag } from "./ui.jsx";
import { FriendlyError } from "./FriendlyError.jsx";

const PAGE_SIZE = 10;
export const questionPageAt = position => Math.floor(position / PAGE_SIZE) + 1;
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

export function Questions({id,generated,params,active}) {
  const query = params.get("questionSearch") ?? params.get("q") ?? "";
  const page = positive(params.get("questionPage")), offset = (page-1)*PAGE_SIZE;
  const list = useReplayContent(id,"questions",{q:query,offset,limit:PAGE_SIZE,summary_only:true});
  const rows = list.data?.items || [], total = list.data?.total;
  const questionId = params.get("questionId"), repeat = Number(params.get("questionRepeat")||0);
  const match = rows.findIndex(r=>r.question_id === questionId && Number(r.repeat||0) === repeat);
  const index = Math.max(0, match);
  const locate = !!(active && questionId && !query && rows.length && match < 0);
  const location = useReplayContent(id,"questions",{question_id:questionId,repeat,summary_only:true},{enabled:locate});
  const summary = rows[index];
  const detail = useReplayContent(id,"questions",{q:query,offset:offset+index,limit:1,complete:true},{enabled:!!summary});
  const question = detail.data?.items?.[0], tab = params.get("answerView") || "sources";
  const sources = question?.retrieved || [], selected = Math.max(0,sources.findIndex((r,i)=>rankOf(r,i) === positive(params.get("rank"))));
  const choosePage = next => setRouteParams({questionPage:next/PAGE_SIZE+1,questionId:null,questionRepeat:null,rank:null});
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
  const options = [["sources",`검색 근거 ${sources.length}개`],...(question?.answer?[["answer","생성 답변"]]:[]),
    ...(question?.reference_answer?[["reference","참고 답변"]]:[])];
  const view = options.some(([v])=>v===tab) ? tab : "sources";
  return <Panel><SectionHeading title="문항별 결과" description={generated?"문항을 고르면 저장된 판정과 채점 사유, 답변과 검색 근거를 확인할 수 있습니다.":"답변 생성을 생략한 검색 평가입니다. 문항을 골라 검색 근거를 확인하세요."}/>
    <ReaderToolbar active={active} count={(total??0).toLocaleString("ko")+"문항"} search={{label:"문항 검색",placeholder:"질문 또는 문항 ID 검색",value:query,
      onChange:questionSearch=>setRouteParams({questionSearch,q:null,questionPage:1,questionId:null,questionRepeat:null,rank:null})}}/>
    <LoadState {...list} retry={list.reload}>문항 목록을 읽는 중입니다.</LoadState>
    {summary && <div className="content-split question-split"><div className="item-list" aria-label="문항 목록">{rows.map((r,i)=>
      <button type="button" key={r.run_id||r.question_id+"-"+r.repeat} className="item-option" aria-pressed={i===index} onClick={()=>{
        setRouteParams({questionId:r.question_id,questionRepeat:r.repeat||0,rank:null});
        if(matchMedia("(max-width: 48em)").matches) requestAnimationFrame(()=>document.querySelector(".question-reader")?.scrollIntoView({block:"start"}));
      }}><code className="item-eyebrow">{r.question_id}</code><strong>{r.question}</strong>
        {(generated||r.answer_correct!=null||r.grading_reason) && <AnswerGrade row={r}/>}
        <small>{r.error ? "실행 오류" : r.first_gold_rank ? `첫 정답 근거 ${r.first_gold_rank}위` : r.has_gold ? "정답 근거를 찾지 못함" : "검색 결과 저장"}</small></button>)}</div>
      <article className="selected-content question-reader"><code className="eyebrow">{summary.question_id}</code><h3>{summary.question}</h3>
        <LoadState {...detail} retry={detail.reload}>선택한 문항의 근거와 답변을 읽는 중입니다.</LoadState>
        {question && <>{question.error && <FriendlyError><p>{question.error}</p></FriendlyError>}
          <TabBar label="문항 결과 종류" value={view} options={options} onChange={answerView=>setRouteParams({answerView})}/>
          {view==="answer" ? <><AnswerGrade row={question}/><div className="reader-scroll"><CitedAnswer id={id} row={question}/></div></> :
            view==="reference" ? <div className="reader-scroll"><DocumentText text={question.reference_answer}/></div> :
            <QuestionSources id={id} sources={sources} source={sources[selected]} rank={sources[selected] && rankOf(sources[selected],selected)}/>}
          <a className="text-action question-stage-link" href={recordTabHref(id,"stages",{stageSearch:summary.question_id})}>이 문항의 단계별 입출력 보기 →</a>
        </>}
      </article></div>}
    {total===0 && <Empty>검색 조건에 맞는 문항이 없습니다.</Empty>}
    <Pager offset={offset} total={total} limit={PAGE_SIZE} onChange={choosePage}/>
  </Panel>;
}
