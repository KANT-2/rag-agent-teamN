import { useId, useLayoutEffect, useState } from "react";
import { useReplayContent } from "../lib/hooks.js";
import { flowLabel, reasonLabel } from "../lib/labels.js";
import { filteredHref } from "../lib/question-filters.js";
import { chunkHref, navigate, recordTabHref } from "../lib/router.js";
import { Button, LoadState, Panel, SectionHeading, TabBar } from "./ui.jsx";
import { markProps, RankAxis, rankTicks, usePlotWidth } from "./ChartPrimitives.jsx";

const countLabel = (s, unit="개") => s?.count==null?"기록되지 않음":s.count+unit;
const difference = (a,b) => (a-b>0?"+":"")+(a-b);
const stageHref = (id,s,tab,chunk,group) => recordTabHref(id,"stages",{stagePath:s.path,stageRow:s.row,
  stageView:tab,stageSearch:null,stageReading:"io",stageChunk:chunk,stageGroup:group});

function Histogram({stage,parent,maxRank,maxCount,onRank,perEvidence}) {
  const [cursor,setCursor]=useState(0);
  const field=perEvidence?"evidence_ranks":"ranks",unit=perEvidence?"개":"문항";
  const bins=Object.entries(stage[field]);
  if(!bins.length) return <span className="proof-caption">{stage.kind==="citation"?"인용 여부":stage.measured?"정답 근거 없음":"기록되지 않음"}</span>;
  const peak=Math.max(...bins.map(([,n])=>n)), leaders=bins.filter(([,n])=>n===peak).map(([r])=>r+"위");
  const ranks=leaders.length<=2?leaders.join("·"):leaders[0]+` 외 ${leaders.length-1}개 순위`;
  const step=180/maxRank;
  return <div className="viz-histogram"><svg role="group" aria-label={flowLabel(stage.key)+(perEvidence?" 개별 근거 순위별 개수":" 첫 근거 순위별 문항 수")}
    viewBox="0 0 180 64" preserveAspectRatio="none">
    {bins.map(([rank,n],i)=>{
      const label=`${rank}위 · ${perEvidence?"근거 ":""}${n}${unit}`+(perEvidence?` · ${stage.evidence_questions[rank]}문항`:"")+(parent?.measured?` · 부모 ${parent[field][rank] || 0}${unit}`:"");
      const height=62*n/maxCount;
      return <g key={rank} {...markProps(i,label,()=>onRank(rank),Math.min(cursor,bins.length-1),setCursor)}>
        <rect className="viz-hit-target" x={(rank-1)*step} y="0" width={step} height="64"/>
        <rect className="viz-count-bar" x={(rank-1)*step} y={64-height} width={step*0.85} height={height}/>
      </g>;
    })}</svg><div className="viz-axis-caption"><span>1위</span>{maxRank>1&&<span>{maxRank}위</span>}</div>
    <span className="viz-caption" title={leaders.join(" · ")}>가장 많은 순위 구간 · {ranks} {leaders.length>1?"각 ":""}{peak}{unit}</span></div>;
}

const lossCount = stage => Object.values(stage.losses).reduce((sum,n)=>sum+n,0);

function RetentionFunnel({id,stages,total,stepId}) {
  const largest=Math.max(...stages.map(lossCount));
  const countWidth=String(total).length+"ch";
  return <table className="viz-retained-table">
    <caption>잔존 폭 기준 {total}문항 · 이어진 막대는 연속 단계</caption>
    <thead><tr><th scope="col">검색 단계</th><th scope="col">근거 잔존</th><th scope="col">모두 탈락</th></tr></thead>
    <tbody>{stages.map((s,i)=>{
      const loss=lossCount(s), peak=loss>0 && loss===largest;
      const linked=i>0 && s.parents.length===1 && s.parents[0]===stages[i-1].key && stages[i-1].measured>0;
      return <tr key={s.key} className={peak?"viz-peak-loss":undefined}><th scope="row">{flowLabel(s.key)}
        {s.measured>0 && s.measured<total && <small className="viz-caption">{s.measured}문항 평가</small>}</th>
        <td>{s.measured>0 ? <a href={filteredHref(id,s.key,"retained","yes")} aria-label={`${flowLabel(s.key)} · 근거 잔존 ${s.retained}문항 보기`}>
          <svg aria-hidden="true" viewBox={`0 0 ${total} 24`} preserveAspectRatio="none">
            <rect className="viz-count-bar" x={(total-s.retained)/2} y={linked?0:3} width={s.retained} height={linked?24:21}/>
          </svg><strong style={{width:countWidth}}>{s.retained}</strong></a> : <span className="viz-caption">{s.recorded?"판별 불가":"미기록"}</span>}</td>
        <td>{loss>0 ? <a href={"#"+stepId(s.key)} aria-label={`${flowLabel(s.key)} 모두 탈락 ${loss}문항 · 사유 보기`}>
          {peak && <small>최다 </small>}{loss}</a> : s.measured>0?"0":"—"}</td></tr>;
    })}</tbody></table>;
}

function LossReasons({stage,parent,onLoss}) {
  const losses=Object.entries(stage.losses);
  if(!losses.length) return null;
  return <div className="viz-loss"><span>모두 탈락 <strong>{lossCount(stage)}</strong>문항</span>
    <div className="viz-loss-keys">{losses.map(([reason,n])=><Button size="small" key={reason}
      data-tip={reason+(parent?.measured?` · 부모 ${parent.losses[reason] || 0}문항`:"")}
      onClick={()=>onLoss(reason)}>{reasonLabel(reason)} {n}</Button>)}</div>
  </div>;
}

export function PipelineSummary({id,baseline,reportParent=false}) {
  const [distribution,setDistribution]=useState("questions"), perEvidence=distribution==="evidence";
  const state=useReplayContent(id,"pipeline"), previous=useReplayContent(baseline,"pipeline",{}, {enabled:!!baseline});
  const data=state.data, parent=previous.data, stages=data?.stages || [];
  const histograms=stages.map(s=>perEvidence?s.evidence_ranks:s.ranks);
  const maxRank=Math.max(1,...histograms.flatMap(bins=>Object.keys(bins).map(Number)));
  const maxCount=Math.max(1,...histograms.flatMap(bins=>Object.values(bins)));
  const uid=useId(), stepId=key=>uid+"-"+key;
  const byKey=new Map(parent?.stages.map(s=>[s.key,s]));
  const parentOnly=parent?.stages.filter(s=>s.recorded && !stages.some(current=>current.key===s.key));
  return <Panel className="viz-panel pipeline-summary"><SectionHeading title="단계별 정답 근거 잔존"
    description={data && `전체 ${data.total}문항 중 정답 쪽·청크가 지정된 ${data.labeled}문항`}/>
    <LoadState {...state} retry={state.reload}>단계별 후보와 제외 사유를 집계하는 중입니다.</LoadState>
    {baseline && <LoadState {...previous} retry={previous.reload}>부모의 단계 집계를 읽는 중입니다.</LoadState>}
    {data && <>{reportParent && <p className="proof-caption">부모의 문항별 단계가 기록되지 않음</p>}
      {data.labeled>0 && stages.some(s=>s.measured>0) && <RetentionFunnel id={id} stages={stages} total={data.labeled} stepId={stepId}/>}
      {data.labeled>0 && <TabBar label="순위 분포 집계 단위" value={distribution} onChange={setDistribution}
        options={[["questions","문항별 첫 근거"],["evidence","개별 정답 근거"]]}/>}
      {histograms.some(bins=>Object.keys(bins).length>0) && <p className="viz-caption">단계별 순위 분포 · 가로 {maxRank===1?"1":"1–"+maxRank}위 · 세로 0–{maxCount}{perEvidence?"개 근거":"문항"}</p>}
      {stages.length>0 ? <div className="viz-funnel">{stages.map(s=>{
        const p=byKey.get(s.key), name=flowLabel(s.key), open=(facet,value)=>navigate(filteredHref(id,s.key,facet,value));
        return <section className="viz-funnel-step" key={s.key} id={stepId(s.key)}><div className="viz-funnel-label"><h3>{name}</h3>
          <small>{s.parents.length>1?s.parents.map(flowLabel).join(" + "):s.kind==="retrieve"?"검색기 출력":
            s.parents.length?flowLabel(s.parents[0])+" 이후":"검색 결과"}</small></div>
          <div className="viz-retention">{s.measured>0 ? <a href={filteredHref(id,s.key,"retained","yes")}
            aria-label={`${name} · 정답 근거 잔존 ${s.retained}문항 보기`}>
            <span><strong>{s.retained}</strong> / {s.measured}문항</span>
            </a> : <span className="proof-caption">{s.recorded?`순위 판별 불가 · 출력 ${s.recorded}문항`:"기록되지 않음"}</span>}
            {baseline && parent && <small>{p?.measured?`부모 ${p.retained} / ${p.measured}문항`+(s.measured?` · Δ ${difference(s.retained,p.retained)}`:""):"부모 기록되지 않음"}</small>}
          </div><div className="viz-ranks"><span className="viz-caption">{s.kind==="citation"?"답변 사용":perEvidence?
              `순위 확인 ${Object.values(s.evidence_ranks).reduce((a,b)=>a+b,0)} / ${s.evidence_measured}개 근거`:
              `첫 근거 순위 · ${Object.values(s.ranks).reduce((a,b)=>a+b,0)}문항`}</span>
            <Histogram stage={s} parent={p} maxRank={maxRank} maxCount={maxCount} perEvidence={perEvidence} onRank={rank=>open(perEvidence?"evidence_rank":"stage_rank",rank)}/></div>
          <LossReasons stage={s} parent={p} onLoss={reason=>open("loss",reason)}/>
        </section>;
      })}</div> : <p className="proof-caption">문항별 검색 단계가 기록되지 않음</p>}
      {!!parentOnly?.length && <p className="proof-caption">부모에만 기록된 단계 · {parentOnly.map(s=>`${flowLabel(s.key)} ${s.retained}/${s.measured}문항`).join(" · ")}</p>}
    </>}</Panel>;
}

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
