import { useState } from "react";
import { useReplayContent } from "../lib/hooks.js";
import { href } from "../lib/router.js";
import { Field, Select } from "./form.jsx";
import { AnswerGrade, CitedAnswer, questionPageAt } from "./QuestionReader.jsx";
import { DocumentText } from "./ResultData.jsx";
import { Button, Empty, LoadState } from "./ui.jsx";

function Evidence({ row, label, recordId, sourceOffset }) {
  const [index,setIndex] = useState(0);
  const sources = row?.retrieved || [], source = sources[index];
  return <details className="data-group comparison-evidence" open={matchMedia("(min-width: 38em)").matches}>
    <summary>{label} 검색 근거 · {sources.length}개</summary>
    <p className="comparison-source-rank">첫 정답 근거 {row?.has_gold ? row.first_gold_rank ? row.first_gold_rank+"위" : "찾지 못함" : "평가 라벨 없음"}</p>
    {source ? <><Field label={label+" 검색 근거"}><Select value={index} onChange={e=>setIndex(Number(e.target.value))}>
      {sources.map((r,i)=><option key={i} value={i}>{r.rank || i+1}위 · {r.source_file || "문서 정보 없음"} · PDF {(r.pdf_pages || [r.pdf_page]).filter(Boolean).join(", ")}쪽</option>)}
    </Select></Field><div className="comparison-source-body reader-scroll"><DocumentText text={source.text || "근거 본문 미기록"}/></div></>:
    <Empty>저장된 검색 근거가 없습니다.</Empty>}
    {row && <Button size="small" href={href("records",{id:recordId,tab:"questions",questionPage:sourceOffset==null?undefined:questionPageAt(sourceOffset),questionId:row.question_id,questionRepeat:row.repeat,answerView:"answer"})}>실제 근거·답변 보기</Button>}
  </details>;
}
export function AnswerComparison({ a,b,change }) {
  const query = {question_id:change.question_id,repeat:change.repeat,complete:true};
  const left = useReplayContent(a,"questions",query), right = useReplayContent(b,"questions",query);
  const sides = [[a,"기준 실험",left],[b,"비교 실험",right]];
  return <div className="comparison-detail-columns">{sides.map(([id,label,state])=>{
    const row = state.data?.items?.[0];
    return <section key={id}><h3>{label}</h3><LoadState {...state} retry={state.reload}>문항을 읽는 중입니다.</LoadState>
      {row && <div className="comparison-source-answer"><h4>생성 답변</h4>{row.answer ? <CitedAnswer id={id} row={row} sourceOffset={state.data.source_offset}/> : <p>생성 답변 미기록</p>}
        {(row.answer_correct!=null || row.grading_reason) && <AnswerGrade row={row}/>}</div>}
      {!row && !state.loading && !state.error && <Empty>문항 결과가 없습니다.</Empty>}</section>;
  })}{sides.map(([id,label,state])=><Evidence key={id} row={state.data?.items?.[0]} label={label} recordId={id} sourceOffset={state.data?.source_offset}/>)}</div>;
}
