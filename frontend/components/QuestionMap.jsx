import { useEffect, useMemo, useRef, useState } from "react";
import { href, navigate, recordTabHref, setRouteParams } from "../lib/router.js";
import { mapParams, pageAt, questionFilter, rankText } from "../lib/question-filters.js";
import { useReplayContent } from "../lib/hooks.js";
import { Button, LoadState, Panel, SectionHeading, TabBar } from "./ui.jsx";
import { ChartLegend, cursorKey, glyphs, markProps, modes, usePlotWidth, valueLabel } from "./ChartPrimitives.jsx";
import { RankSlope } from "./RankSlope.jsx";
import { cohortLabel } from "../lib/labels.js";

const CELL = 16;
const keyOf = r => r.question_id+" / "+r.repeat;

function cellLabel(row, mode) {
  const value = row[mode] || "unknown";
  const result = mode==="rank_band" && row.rank!=null ? rankText(row.rank) :
    mode==="rank_change" && value!=="unknown" ? rankText(row.before_rank)+" → "+rankText(row.rank) : valueLabel(mode,value);
  return `${row.question_id} · 반복 ${row.repeat+1} · ${row.question || "질문 미기록"} · ${result}`;
}

function CanvasCells({rows,mode,filter,width,cols,height,active,setActive,onOpen,onInspect}) {
  const ref = useRef(null), palette = useRef(null);
  const [focused,setFocused]=useState(false);
  const colors = [...new Set(rows.map(r=>r[mode] || "unknown"))];
  const label = i => cellLabel(rows[i],mode);
  useEffect(()=>{
    const canvas = ref.current, ctx = canvas.getContext("2d");
    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      canvas.width = width*dpr;
      canvas.height = height*dpr;
      ctx.scale(dpr,dpr);
      const styles = Object.fromEntries([...palette.current.children].map(el=>
        [el.dataset.tone,[getComputedStyle(el).color,getComputedStyle(el.firstChild).stroke]]));
      rows.forEach((r,i)=>{
        const value = r[mode] || "unknown", x = i%cols*CELL+2, y = Math.floor(i/cols)*CELL+2;
        ctx.save(); ctx.translate(x,y);
        const dim=filter && value!==filter;
        if(dim) {
          ctx.strokeStyle=styles[value][0];ctx.setLineDash([2,2]);ctx.strokeRect(0,0,12,12);ctx.setLineDash([]);
        } else {
          ctx.fillStyle=styles[value][0];ctx.fillRect(0,0,12,12);
        }
        ctx.strokeStyle = styles[value][dim?0:1]; ctx.lineWidth = 1.4; ctx.stroke(new Path2D(glyphs[value]));
        if(i===active && focused) {
          ctx.globalAlpha=1;ctx.strokeStyle=getComputedStyle(canvas).color;ctx.strokeRect(-1,-1,14,14);
        }
        ctx.restore();
      });
    };
    draw();
    const observer = new MutationObserver(draw), media=matchMedia("(prefers-color-scheme: dark)");
    observer.observe(document.documentElement,{attributes:true,attributeFilter:["data-theme"]});
    media.addEventListener("change",draw);
    return ()=>{observer.disconnect();media.removeEventListener("change",draw);};
  },[rows,mode,filter,width,height,cols,active,focused]);
  function pointed(e) {
    const box = ref.current.getBoundingClientRect(), col = Math.floor((e.clientX-box.left)/CELL);
    const i = Math.floor((e.clientY-box.top)/CELL)*cols+col;
    return col<cols && i>=0 && i<rows.length ? i : null;
  }
  return <><span hidden ref={palette}>{colors.map(value=><svg data-tone={value} key={value}><path className="viz-glyph"/></svg>)}</span>
    <canvas className="viz-canvas" ref={ref} tabIndex={0} role="button" aria-label={label(active)}
      onFocus={()=>{setFocused(true);onInspect(label(active));}} onBlur={()=>setFocused(false)} onPointerMove={e=>{const i=pointed(e);if(i!=null)onInspect(label(i));}}
      onClick={e=>{const i=pointed(e);if(i!=null)onOpen(rows[i]);}}
      onKeyDown={e=>{
        const next=cursorKey(e.key,active,rows.length,cols);
        if(next!=null){e.preventDefault();setActive(next);onInspect(label(next));}
        if(e.key===" "||e.key==="Enter"){e.preventDefault();onOpen(rows[active]);}
      }}/></>;
}

function CohortGrid({name,rows,mode,filter,onOpen,onInspect,canvas}) {
  const [ref,width] = usePlotWidth(), [cursor,setCursor] = useState(0);
  const active=Math.min(cursor,rows.length-1), cols=Math.max(1,Math.floor(width/CELL)), height=Math.ceil(rows.length/cols)*CELL;
  return <section className="viz-cohort"><h3>{cohortLabel(name)} <small>{rows.length}문항</small></h3>
    <div className="viz-cell-area" ref={ref}>{width>0 && (canvas ?
      <CanvasCells {...{rows,mode,filter,width,cols,height,active,onOpen,onInspect}} setActive={setCursor}/> :
      <svg className="viz-cells" width="100%" height={height} role="group" aria-label={cohortLabel(name)+" 문항 격자"}>
        {rows.map((row,i)=>{
          const value=row[mode] || "unknown", label=cellLabel(row,mode);
          const props=markProps(i,label,()=>onOpen(row),active,setCursor,cols);
          return <g {...props} key={keyOf(row)} className={"viz-cell"+(filter&&filter!==value?" viz-dim":"")}
            transform={`translate(${i%cols*CELL+2} ${Math.floor(i/cols)*CELL+2})`} data-tone={value}
            onPointerEnter={()=>onInspect(label)} onFocus={()=>{setCursor(i);onInspect(label);}}>
            <rect className="viz-hit-target" x="-2" y="-2" width={CELL} height={CELL}/>
            <rect width="12" height="12" rx="2"/><path d={glyphs[value]} className="viz-glyph"/>
          </g>;
        })}</svg>)}</div></section>;
}

export function QuestionMap({id,baseline,params,compare=false,overview=false,reportParent=false}) {
  const state=useReplayContent(id,"question_map",{baseline});
  const [inspected,setInspected] = useState("");
  const data=state.data;
  const rows=useMemo(()=>compare ? (data?.items || []).filter(r=>r.common) : data?.items || [],[data,compare]);
  const groups=useMemo(()=>{
    const result=new Map();
    for(const r of rows) {
      if(!result.has(r.cohort)) result.set(r.cohort,[]);
      result.get(r.cohort).push(r);
    }
    return [...result];
  },[rows]);
  const counts=compare ? data?.common_counts : data?.counts;
  const choices=Object.keys(modes).filter(m=>(!compare || m.endsWith("_change")) && Object.entries(counts?.[m]||{}).some(([v,n])=>v!=="unknown" && n));
  const filter=questionFilter(params), requested=params.has("answerTransition") ? "answer_change" : params.get("mapMode");
  const mode=choices.includes(requested)?requested:choices[0], value=mode && filter.facet===mode ? filter.value : "";
  const measured=rows.length-(counts?.[mode]?.unknown || 0);
  const openPair=row=>navigate(href("compare",{a:baseline,b:id,mapMode:mode,mapValue:mode==="rank_change"?value:null,
    answerTransition:mode==="answer_change"?value:null,compareQuestion:row.question_id,compareRepeat:row.repeat}));
  const onOpen=row=>{
    if(compare){openPair(row);return;}
    const keep=value && row[mode]===value;
    const offset=keep ? rows.filter(r=>r[mode]===value).indexOf(row) : row.position;
    navigate(recordTabHref(id,"questions",{...mapParams(mode,keep?value:null),questionSearch:null,
      questionId:row.question_id,questionRepeat:row.repeat,questionPage:pageAt(offset),reading:"question"}));
  };
  const choose=(next,v)=>{setInspected("");setRouteParams(mapParams(next,v));};
  const compareHref=baseline && href("compare",{a:baseline,b:id,mapMode:mode?.endsWith("_change")?mode:null,
    answerTransition:filter.facet==="answer_change"?value:null,mapValue:filter.facet==="rank_change"?value:null});
  return <><Panel className="viz-panel question-map"><SectionHeading title={compare?"문항별 전후 전환":"문항 지도"}
    description={data && `${compare?"공통 ":""}${rows.length.toLocaleString("ko")}문항 · 한 칸에 한 문항과 반복 회차`}>
    {overview && baseline && <Button size="small" href={compareHref}>부모와 비교</Button>}</SectionHeading>
    <LoadState {...state} retry={state.reload}>문항 지도를 읽는 중입니다.</LoadState>
    {data && <>{choices.length>0 && <TabBar label="문항 지도 색 기준" value={mode} onChange={m=>choose(m,null)} options={choices.map(m=>[m,modes[m][0]])}/>}
      {mode ? <><div className="viz-measure"><strong>{modes[mode][0]}</strong><span>평가 가능 {measured} / {rows.length}문항</span></div>
        <ChartLegend mode={mode} counts={counts[mode]} value={value} onSelect={v=>choose(mode,v)}/></> :
        <p className="proof-caption">순위·판정이 기록되지 않음 · {rows.length}문항</p>}
      <div className="viz-cohorts">{groups.map(([name,members])=><CohortGrid key={name || ""} name={name}
        rows={members} mode={mode} filter={value} onOpen={onOpen} onInspect={setInspected} canvas={rows.length>=2000}/>)}</div>
      <div className="viz-map-footer"><p className="viz-inspect" aria-live="polite">{inspected ||
        "방향키로 문항을 이동하고 Enter로 상세를 엽니다."}</p>
        {overview && value && <Button size="small" href={recordTabHref(id,"questions",{...mapParams(mode,value),questionSearch:null,reading:"list"})}>
          선택한 {counts[mode][value] || 0}문항 보기</Button>}</div>
      {reportParent && <p className="proof-caption">부모의 문항별 평가 결과가 기록되지 않음</p>}
      {baseline && !data.common && <p className="proof-caption">같은 문항 ID와 반복 회차로 대조할 수 있는 문항이 없습니다.</p>}
    </>}</Panel>
    {(compare || overview) && baseline && data?.common>0 && <RankSlope rows={value ? rows.filter(r=>r[mode]===value) : rows} filterLabel={value && valueLabel(mode,value)} onOpen={openPair}/>}
  </>;
}
