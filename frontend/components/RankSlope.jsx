import { useMemo, useState } from "react";
import { inRankCell, rankChanged, rankText } from "../lib/question-filters.js";
import { densityLevel, markProps, RankAxis, rankBands, rankTicks, ValueMark, valueLabels } from "./ChartPrimitives.jsx";
import { Button, Panel, SectionHeading } from "./ui.jsx";
import { Field, Select } from "./form.jsx";

const lineLimit = 20;

function RankLines({rows,onOpen}) {
  const [cursor,setCursor]=useState(0);
  const active=Math.min(cursor,rows.length-1), current=rows[active];
  const ranks=rows.flatMap(r=>[r.before_rank,r.rank]).filter(n=>n!=null);
  const low=Math.min(...ranks), high=Math.max(...ranks);
  const missing=rows.some(r=>r.before_rank==null || r.rank==null);
  const top=36,bottom=155,none=190,x1=86,x2=274;
  const y=n=>n==null?none:high===low?top+35:top+(n-low)*(bottom-top)/(high-low);
  const name=r=>`${r.question_id} · ${rankText(r.before_rank)} → ${rankText(r.rank)} · ${r.question}`;
  const points=r=>`M${x1} ${y(r.before_rank)} L${x2} ${y(r.rank)}`;
  return <div className="viz-slope-layout"><svg role="group" aria-label="기준과 비교 순위 기울기 차트"
    viewBox={`0 0 340 ${missing?212:176}`} className="viz-slope">
    <RankAxis ticks={rankTicks(low,high)} y={y} start={48} end={310} missingY={missing?none:null}/>
    <g className="viz-axis-title" textAnchor="middle"><text x={x1} y="16">기준 순위</text><text x={x2} y="16">비교 순위</text></g>
    {rows.map((r,i)=><g key={r.position} className="viz-slope-mark" data-tone={r.rank_change}
      {...markProps(i,name(r),()=>onOpen(r),active,setCursor)} onPointerEnter={()=>setCursor(i)}>
      <path className="viz-line-hit" d={points(r)}/><path className="viz-slope-line" d={points(r)}/>
      <circle cx={x1} cy={y(r.before_rank)} r="3"/><circle cx={x2} cy={y(r.rank)} r="3"/></g>)}
    <path aria-hidden="true" className="viz-current-line" data-tone={current.rank_change} d={points(current)}/>
  </svg><div className="viz-slope-detail"><Field label="순위가 달라진 문항"><Select value={active} onChange={e=>setCursor(Number(e.target.value))}>
    {rows.map((r,i)=><option key={r.position} value={i}>{r.question_id} · {rankText(r.before_rank)} → {rankText(r.rank)}</option>)}</Select></Field>
    <p>{current.question}</p><Button size="small" onClick={()=>onOpen(current)}>이 문항의 근거 대조</Button>
  </div></div>;
}

function moveBetweenCells(event) {
  const link=event.target.closest("a");
  if (!link) return;
  if (event.key===" ") { event.preventDefault(); link.click(); return; }
  const table=event.currentTarget, links=table.querySelectorAll("a"), cells=Array.from(table.tBodies[0].querySelectorAll("td"));
  let next;
  if (event.key==="Home") next=links[0];
  else if (event.key==="End") next=links[links.length-1];
  else {
    const delta={ArrowLeft:-1,ArrowRight:1,ArrowUp:-rankBands.length,ArrowDown:rankBands.length}[event.key];
    if (!delta) return;
    for (let i=cells.indexOf(link.parentElement)+delta; cells[i] && !next; i+=delta) next=cells[i].querySelector("a");
  }
  event.preventDefault();
  next?.focus();
}

function RankMatrix({rows,cellHref,from,to,onOpen}) {
  const counts=useMemo(()=>{
    const cells=new Map();
    for (const row of rows) {
      const key=row.before_rank_band+"/"+row.rank_band;
      cells.set(key,(cells.get(key) || 0)+1);
    }
    return cells;
  },[rows]);
  const max=Math.max(...counts.values());
  const selectedRows=from && to ? rows.filter(row=>inRankCell(row,from,to)) : [];
  return <><table className="viz-matrix viz-heatmap" onKeyDown={moveBetweenCells}>
    <caption>순위 구간별 전이 · 칸을 선택하면 해당 문항 목록을 엽니다.</caption>
    <thead><tr><td/><th scope="colgroup" colSpan={rankBands.length}>비교 순위 →</th></tr>
      <tr><th scope="col">기준 ↓</th>{rankBands.map(b=><th key={b} scope="col">{valueLabels[b]}</th>)}</tr></thead>
    <tbody>{rankBands.map(a=><tr key={a}><th scope="row">{valueLabels[a]}</th>
      {rankBands.map(b=>{
        const n=counts.get(a+"/"+b) || 0, selected=a===from && b===to;
        return <td key={b}>{n ? <a href={cellHref(a,b)} data-density={densityLevel(n,max)}
          aria-current={selected?"true":undefined} onClick={selected?()=>document.querySelector(".changed-questions")?.focus():undefined}
          aria-label={`기준 ${valueLabels[a]} → 비교 ${valueLabels[b]} · ${n}문항 보기`}>{n}</a> : <span data-density="0">0</span>}</td>;
      })}</tr>)}</tbody>
  </table>
    {selectedRows.length>0 && selectedRows.length<=lineLimit && <details className="viz-matrix-lines">
      <summary>{valueLabels[from]} → {valueLabels[to]} · {selectedRows.length}문항 개별 순위선 보기</summary>
      <RankLines rows={selectedRows} onOpen={onOpen}/></details>}
  </>;
}

export function RankSlope({rows,onOpen,filterLabel,cellHref,from,to,compact=false}) {
  const changed=useMemo(()=>rows.filter(rankChanged),[rows]);
  const improved=changed.filter(r=>r.rank_change==="improved").length;
  const measured=rows.filter(r=>r.common && r.rank_change!=="unknown").length;
  const matrix=changed.length>lineLimit;
  const description = `${filterLabel?filterLabel+" · ":""}비교 가능 ${measured}문항 중 순위가 달라진 ${changed.length}문항`;
  const plot = changed.length>0 && (matrix ? <RankMatrix rows={changed} {...{cellHref,from,to,onOpen}}/> : <RankLines rows={changed} onOpen={onOpen}/>);
  if (compact) return <details className="rank-slope rank-disclosure">
    <summary>순위 전이 보기 <span>개선 {improved} · 저하 {changed.length-improved}</span></summary>
    <p className="viz-caption">{description}</p>{plot}
  </details>;
  return <Panel className="viz-panel rank-slope"><SectionHeading title="첫 정답 근거 순위 변화" description={description}/>
    {changed.length>0 && <><div className="viz-slope-key"><span><ValueMark value="improved"/>개선 {improved}</span>
      <span><ValueMark value="regressed"/>저하 {changed.length-improved}</span></div>
      {plot}</>}
  </Panel>;
}
