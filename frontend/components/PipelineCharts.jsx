import { useLayoutEffect, useState } from "react";
import { useReplayContent } from "../lib/hooks.js";
import { flowLabel } from "../lib/labels.js";
import { chunkHref, recordTabHref } from "../lib/router.js";
import { Button, LoadState, TabBar } from "./ui.jsx";
import { markProps, RankAxis, rankTicks, usePlotWidth } from "./ChartPrimitives.jsx";

const countLabel = (s, unit="개") => s?.count==null?"기록되지 않음":s.count+unit;
const stageHref = (id,s,tab,chunk,group) => recordTabHref(id,"stages",{stagePath:s.path,stageRow:s.row,
  stageView:tab,stageSearch:null,stageReading:"io",stageChunk:chunk,stageGroup:group});

const goldLabel = g => g.chunk_id || (g.source_file+" · "+g.page+"쪽");
const evidenceState = (s,p) => !p || p.state==="unknown"?"기록되지 않음":p.state==="miss"?
  (s.kind==="citation"?"인용 없음":"후보에 없음"):p.state==="dropped"?p.reasons.join(" + "):
  s.kind==="citation"?(p.labels?.map(l=>`[${l}]`).join(" ") || "인용됨"):`${p.earlier_unknown?"확인된 ":""}${p.rank}위`;
function PointShape({series,drop}) {
  if(drop) return <path d="M-4 -4L4 4M4 -4L-4 4" className="viz-drop-cross"/>;
  if(series%4===1) return <rect x="-4" y="-4" width="8" height="8"/>;
  if(series%4===2) return <path d="M0 -6L6 0L0 6L-6 0Z"/>;
  if(series%4===3) return <path d="M0 -5L5 4H-5Z"/>;
  return <circle r="4.5"/>;
}

function EvidenceMark({series}) {
  return <svg className="viz-swatch" viewBox="-7 -7 14 14" data-series={series%4} aria-hidden="true"><PointShape series={series}/></svg>;
}

function stageValue(stage,point) {
  if (point?.state==="dropped") return "탈락";
  if (point?.labels?.length>1) return `[${point.labels[0]}] 외 ${point.labels.length-1}개`;
  return evidenceState(stage,point);
}

function BumpChart({flow,id,question,repeat,matched}) {
  const {gold,stages}=flow;
  const [chosen,setChosen]=useState(null),[focus,setFocus]=useState(0),[highlight,setHighlight]=useState(null);
  const series=highlight ?? (gold.length===1?0:null);
  const ranks=stages.filter(s=>s.kind!=="citation").flatMap(s=>s.points.flatMap((p,j)=>
    p.state==="found" && (series==null || j===series)?[p.rank]:[]));
  const low=ranks.length?Math.min(...ranks):1, high=ranks.length?Math.max(...ranks):1;
  const [scroll,available]=usePlotWidth();
  const top=series==null?72:94, bottom=top+(low===high?0:105), drop=bottom+32;
  const gutter=42, inset=4, spacing=Math.max(114,(available-gutter-inset)/stages.length);
  const x=i=>gutter+(i+.5)*spacing, width=gutter+stages.length*spacing+inset;
  const y=r=>low===high?top:top+(r-low)*(bottom-top)/(high-low);
  const byKey=new Map(stages.map((s,i)=>[s.key,i]));
  const dots=[],lines=[];
  for(const [i,s] of stages.entries()){
    for(const [j,p] of s.points.entries()){
      if((series!=null && j!==series) || !["found","dropped"].includes(p.state)) continue;
      const prior=s.parents.map(k=>dots.find(d=>d.stage===byKey.get(k)&&d.series===j&&d.found)).filter(Boolean);
      const cy=p.state==="dropped"?drop:s.kind==="citation"?(prior[0]?.y ?? (top+bottom)/2):y(p.rank);
      const d={stage:i,series:j,x:x(i),y:cy,found:p.state==="found"};
      for(const from of prior)lines.push({from,to:d});
      dots.push(d);
    }
  }
  // Separate coincident evidence horizontally within a stage, preserving its exact rank.
  const coincident=new Map();
  for(const dot of dots){
    const key=dot.stage+"/"+dot.y;
    if(!coincident.has(key)) coincident.set(key,[]);
    coincident.get(key).push(dot);
  }
  for(const group of coincident.values()){
    const gap=Math.min(12,spacing/(group.length+1));
    group.forEach((d,i)=>{d.x+=(i-(group.length-1)/2)*gap;});
  }
  const hasDrop=dots.some(d=>!d.found);
  const height=dots.length?(hasDrop?drop:bottom)+18:series==null?57:78;
  const firstHit=dots.findIndex(d=>d.found), firstX=dots[firstHit]?.x;
  useLayoutEffect(()=>{
    const plot=scroll.current;
    if (available && firstX>available && plot.scrollLeft===0) {
      plot.scrollLeft=firstX-spacing/2;
      setFocus(stages.length+firstHit);
    }
  },[scroll,available,firstHit,firstX,spacing,stages.length]);
  const chosenStage=chosen?stages[chosen.stage]:null, target=gold[chosen?.series], point=chosenStage?.points[chosen?.series];
  const links=chosenStage?.path && chosenStage.row!=null;
  const sourcePoint=point?.chunk_id?point:chosenStage?.parents.map(k=>stages[byKey.get(k)]?.points[chosen.series]).find(p=>p?.chunk_id);
  const file=sourcePoint?.source_file || target?.source_file, page=target?.page || sourcePoint?.page;
  const select=(stage,series)=>setChosen({stage,series});
  return <><p className="proof-caption">{gold.length?`${matched?"근거 문구가 일치한 청크":"정답 쪽·청크"} ${gold.length}개 · 각 단계에서 처음 일치한 후보 순위`:"정답 쪽·청크가 기록되지 않음"}</p>
    {gold.length>0 && <div className="viz-legend" role="group" aria-label="흐름에 표시할 정답 근거">
      {gold.map((g,j)=><Button key={j} size="small" aria-pressed={highlight===j} onClick={()=>{setHighlight(highlight===j?null:j);setFocus(0);}}>
        <EvidenceMark series={j}/><span>{goldLabel(g)}</span></Button>)}</div>}
    {width>available && <p className="viz-scroll-hint">좌우로 스크롤해 모든 단계를 볼 수 있습니다.</p>}
    <div ref={scroll} className="viz-flow-scroll" role="region" tabIndex={0} aria-label="검색 흐름 차트 · 가로 스크롤">
      <svg className="viz-bump" width={width} height={height} role="group" aria-label={`${question} 검색 단계 ${stages.length}개, 정답 근거 ${gold.length}개`}>
        <RankAxis ticks={ranks.length?rankTicks(low,high):[]} y={y} start={gutter} end={width-inset}
          missingY={hasDrop?drop:null} missingLabel="탈락"/>
        {stages.map((s,i)=>{
          const label=flowLabel(s.key), tip=`${label} · ${countLabel(s)} · 상세 보기`;
          return <g className="viz-stage-node" key={s.key} transform={`translate(${x(i)} 0)`}
            {...markProps(i,tip,()=>select(i,null),focus,setFocus)}>
            <rect x={-(spacing-8)/2} y="4" width={spacing-8} height="47" rx="5"/><text y="24" textAnchor="middle">{label.length>13?label.slice(0,12)+"…":label}</text>
            <text className="viz-subtext" y="41" textAnchor="middle">{s.count==null?"기록되지 않음":(s.kind==="citation"?"인용 ":"후보 ")+countLabel(s)}</text>
            {series!=null && <text className="viz-point-label" y="71" textAnchor="middle">{stageValue(s,s.points[series])}</text>}
          </g>;
        })}
        {lines.map(({from,to})=><path key={from.stage+"-"+to.stage+"-"+to.series}
          className={"viz-bump-line"+(to.found?"":" viz-dashed")} data-series={to.series%4}
          d={`M${from.x} ${from.y} L${to.x} ${to.y}`}/>)}
        {dots.map((d,i)=>{
          const s=stages[d.stage],p=s.points[d.series],label=goldLabel(gold[d.series])+" · "+flowLabel(s.key)+" · "+evidenceState(s,p);
          return <g key={d.stage+"-"+d.series} className="viz-bump-point" data-series={d.series%4} transform={`translate(${d.x} ${d.y})`}
            {...markProps(stages.length+i,label,()=>select(d.stage,d.series),focus,setFocus)}>
            <circle className="viz-hit-target" r="10"/><PointShape series={d.series} drop={!d.found}/>
          </g>;
        })}
      </svg></div>
    {chosenStage && <div className="viz-point-detail" aria-live="polite"><strong>{flowLabel(chosenStage.key)} · {countLabel(chosenStage)}</strong>
      {target && <p>{goldLabel(target)} · {evidenceState(chosenStage,point)}{point?.score!=null && ` · 점수 ${point.score}`}</p>}
      <div className="actions">{links && ["input","output"].map((tab,i)=><a key={tab} href={stageHref(id,chosenStage,tab,sourcePoint?.chunk_id,point?.state==="dropped"?"excluded":null)}>{i?"단계 출력":"단계 입력"}</a>)}
        {sourcePoint?.chunk_id && <a href={chunkHref(id,sourcePoint.chunk_id,page)}>근거 본문</a>}
        {!links && chosenStage.count!=null && chosenStage.kind!=="citation" && <a href={recordTabHref(id,"questions",{questionId:question,questionRepeat:repeat,answerView:"sources",reading:"question"})}>저장된 검색 근거</a>}
        {file && page && <a href={recordTabHref(id,"documents",{document:file,page,pageSearch:null})}>PDF {page}쪽</a>}
        {chosenStage.kind==="citation" && chosenStage.count!=null && <a href={recordTabHref(id,"questions",{questionId:question,questionRepeat:repeat,answerView:"answer",reading:"question"})}>생성 답변</a>}
        {!links && chosenStage.count==null && <span className="proof-caption">단계 입출력이 기록되지 않음</span>}
      </div></div>}
    {gold.length>0 && <ul className="viz-outcomes">{gold.map((g,j)=>{
      const final=stages.find(s=>s.kind==="context"),cite=stages.find(s=>s.kind==="citation");
      const dropped=stages.filter(s=>s.kind!=="citation" && s.points[j]?.state==="dropped");
      return <li key={j}><strong>{gold.length>1 && <EvidenceMark series={j}/>} {g.chunk_id || g.page+"쪽"}</strong>
        <span>최종 문맥 {evidenceState(final,final?.points[j])}</span><span>답변 인용 {cite?.points[j]?.state==="dropped"?"없음":evidenceState(cite,cite?.points[j])}</span>
        {dropped.map(s=><button type="button" className="text-action" key={s.key}
          onClick={()=>select(byKey.get(s.key),j)}>{flowLabel(s.key)} 탈락 · {s.points[j].reasons.join(" + ")}</button>)}</li>;
    })}</ul>}
  </>;
}

export function QuestionFlow({id,question,repeat=0}) {
  const [basis,setBasis]=useState("gold"), query={question_id:question,repeat};
  const original=useReplayContent(id,"question_flow",query,{enabled:!!question});
  const matched=basis==="matched_chunks" && original.data?.matched_chunks>0;
  const chunks=useReplayContent(id,"question_flow",{...query,basis:"matched_chunks"},{enabled:!!matched});
  const state=matched?chunks:original;
  return <section className="viz-panel question-flow"><h3>정답 근거의 검색 흐름</h3>
    {original.data?.matched_chunks>0 && <TabBar label="추적할 근거 기준" value={matched?"matched_chunks":"gold"} onChange={setBasis}
      options={[["gold","정답 쪽·청크"],["matched_chunks","근거 문구 일치 청크",original.data.matched_chunks]]}/>}
    <LoadState {...state} retry={state.reload}>문항의 단계별 순위를 읽는 중입니다.</LoadState>
    {state.data && (state.data.stages.length ? <BumpChart key={question+"-"+repeat+"-"+matched} flow={state.data}
      id={id} question={question} repeat={repeat} matched={matched}/> :
      <p className="proof-caption">이 문항의 검색 흐름이 기록되지 않음</p>)}</section>;
}
