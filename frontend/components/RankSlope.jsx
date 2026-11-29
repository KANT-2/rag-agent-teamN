import { useMemo, useState } from "react";
import { rankText } from "../lib/question-filters.js";
import { markProps, RankAxis, rankTicks, ValueMark } from "./ChartPrimitives.jsx";
import { Button, Panel, SectionHeading } from "./ui.jsx";
import { Field, Select } from "./form.jsx";

export function RankSlope({rows,onOpen,filterLabel}) {
  const changed=useMemo(()=>rows.filter(r=>["improved","regressed"].includes(r.rank_change)),[rows]);
  const [cursor,setCursor]=useState(0);
  const active=Math.min(cursor,changed.length-1), current=changed[active];
  const ranks=changed.flatMap(r=>[r.before_rank,r.rank]).filter(n=>n!=null);
  const low=ranks.length?Math.min(...ranks):1, high=ranks.length?Math.max(...ranks):1;
  const missing=changed.some(r=>r.before_rank==null || r.rank==null);
  const top=36,bottom=155,none=190,x1=86,x2=274;
  const y=n=>n==null?none:high===low?top+35:top+(n-low)*(bottom-top)/(high-low);
  const name=r=>`${r.question_id} · ${rankText(r.before_rank)} → ${rankText(r.rank)} · ${r.question}`;
  const points=r=>`M${x1} ${y(r.before_rank)} L${x2} ${y(r.rank)}`;
  const improved=changed.filter(r=>r.rank_change==="improved").length;
  const measured=rows.filter(r=>r.common && r.rank_change!=="unknown").length;
  return <Panel className="viz-panel rank-slope"><SectionHeading title="첫 정답 근거 순위 변화"
    description={`${filterLabel?filterLabel+" · ":""}비교 가능 ${measured}문항 중 순위가 달라진 ${changed.length}문항 · 선 하나에 한 문항`}/>
    {changed.length>0 && <div className="viz-slope-key"><span><ValueMark value="improved"/>개선 {improved}</span>
      <span><ValueMark value="regressed"/>저하 {changed.length-improved}</span></div>}
    {changed.length>0 && <div className="viz-slope-layout"><svg role="group" aria-label="기준과 비교 순위 기울기 차트"
      viewBox={`0 0 340 ${missing?212:176}`} className="viz-slope">
      <RankAxis ticks={rankTicks(low,high)} y={y} start={48} end={310} missingY={missing?none:null}/>
      <g className="viz-axis-title" textAnchor="middle"><text x={x1} y="16">기준 순위</text><text x={x2} y="16">비교 순위</text></g>
      {changed.map((r,i)=><g key={r.position} className="viz-slope-mark" data-tone={r.rank_change}
        {...markProps(i,name(r),()=>onOpen(r),active,setCursor)} onPointerEnter={()=>setCursor(i)}>
        <path className="viz-line-hit" d={points(r)}/><path className="viz-slope-line" d={points(r)}/>
        <circle cx={x1} cy={y(r.before_rank)} r="3"/><circle cx={x2} cy={y(r.rank)} r="3"/></g>)}
      <path aria-hidden="true" className="viz-current-line" data-tone={current.rank_change} d={points(current)}/>
    </svg><div className="viz-slope-detail"><Field label="순위가 달라진 문항"><Select value={active} onChange={e=>setCursor(Number(e.target.value))}>
      {changed.map((r,i)=><option key={r.position} value={i}>{r.question_id} · {rankText(r.before_rank)} → {rankText(r.rank)}</option>)}</Select></Field>
      <p>{current.question}</p><Button size="small" onClick={()=>onOpen(current)}>이 문항의 근거 대조</Button>
    </div></div>}</Panel>;
}
