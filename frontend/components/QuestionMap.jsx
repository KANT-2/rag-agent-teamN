import { useEffect, useMemo, useRef, useState } from "react";
import { href, navigate, recordTabHref, setRouteParams } from "../lib/router.js";
import { mapParams, pageAt, questionFilter, rankText } from "../lib/question-filters.js";
import { useReplayContent } from "../lib/hooks.js";
import { Button, LoadState, Panel, SectionHeading, TabBar } from "./ui.jsx";
import { ChartLegend, cursorKey, glyphs, markProps, modes, tile, Tile, usePlotWidth, ValueMark, valueLabel } from "./ChartPrimitives.jsx";
import { RankSlope } from "./RankSlope.jsx";
import { cohortLabel } from "../lib/labels.js";

const tilePitch = tile.pitch;
const keyOf = r => r.question_id+" / "+r.repeat;

function cellLabel(row, mode) {
  const value = row[mode] || "unknown";
  const result = mode==="rank_band" && row.rank!=null ? rankText(row.rank) :
    mode==="rank_change" && value!=="unknown" ? rankText(row.before_rank)+" → "+rankText(row.rank) : valueLabel(mode,value);
  return [cohortLabel(row.cohort), row.question_id, `반복 ${row.repeat+1}`, result, row.question || "질문 미기록"].join(" · ");
}

function CanvasCells({rows,mode,filter,width,cols,step,height,active,setActive,onOpen,onInspect}) {
  const ref = useRef(null), palette = useRef(null);
  const [focused,setFocused]=useState(false);
  const colors = useMemo(()=>[...new Set(rows.map(r=>r[mode] || "unknown"))],[rows,mode]);
  const label = i => cellLabel(rows[i],mode);
  useEffect(()=>{
    const canvas = ref.current, ctx = canvas.getContext("2d");
    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(width*dpr);
      canvas.height = Math.round(height*dpr);
      const scale = step/tilePitch;
      ctx.scale(dpr*scale,dpr*scale);
      const styles = new Map([...palette.current.children].map(el=>{
        const rect=getComputedStyle(el.querySelector("rect")), glyph=el.querySelector("path");
        return [el.dataset.tone,{fill:rect.fill,edge:rect.stroke,strokeWidth:parseFloat(rect.strokeWidth),ink:glyph && getComputedStyle(glyph).stroke,
          path:glyph && new Path2D(glyphs[el.dataset.tone])}];
      }));
      const square = new Path2D();
      square.roundRect(tile.inset,tile.inset,tile.size,tile.size,tile.radius);
      ctx.lineCap="round";
      ctx.lineJoin="round";
      const focusInk=getComputedStyle(canvas).color;
      rows.forEach((r,i)=>{
        const value=r[mode] || "unknown", style=styles.get(value);
        ctx.save();
        ctx.translate(i%cols*tilePitch,Math.floor(i/cols)*tilePitch);
        ctx.fillStyle=style.fill; ctx.fill(square);
        ctx.strokeStyle=style.edge; ctx.lineWidth=style.strokeWidth;
        if (filter && value!==filter) ctx.setLineDash([2,2]);
        ctx.stroke(square);
        ctx.setLineDash([]);
        if (style.path && style.ink!=="none") {
          ctx.strokeStyle=style.ink; ctx.lineWidth=1.6; ctx.stroke(style.path);
        }
        if (i===active && focused) {
          ctx.strokeStyle=focusInk; ctx.lineWidth=1.5; ctx.strokeRect(1,1,tilePitch-2,tilePitch-2);
        }
        ctx.restore();
      });
    };
    draw();
    const observer = new MutationObserver(draw), media=matchMedia("(prefers-color-scheme: dark)");
    observer.observe(document.documentElement,{attributes:true,attributeFilter:["data-theme"]});
    media.addEventListener("change",draw);
    return ()=>{observer.disconnect();media.removeEventListener("change",draw);};
  },[rows,mode,filter,width,height,cols,step,active,focused]);
  function pointed(e) {
    const box=ref.current.getBoundingClientRect(), col=Math.floor((e.clientX-box.left)/step);
    const i=Math.floor((e.clientY-box.top)/step)*cols+col;
    return col>=0 && col<cols && i>=0 && i<rows.length ? i : null;
  }
  return <><span hidden ref={palette}>{colors.map(v=><ValueMark key={v} value={v} dim={filter && filter!==v}/>)}</span>
    <canvas className="viz-canvas" ref={ref} tabIndex={0} role="button" aria-label={label(active)}
      onFocus={()=>{setFocused(true);onInspect(label(active));}} onBlur={()=>setFocused(false)} onPointerMove={e=>{const i=pointed(e);if(i!=null)onInspect(label(i));}}
      onClick={e=>{const i=pointed(e);if(i!=null)onOpen(rows[i]);}}
      onKeyDown={e=>{
        const next=cursorKey(e.key,active,rows.length,cols);
        if(next!=null){e.preventDefault();setActive(next);onInspect(label(next));}
        if(e.key===" "||e.key==="Enter"){e.preventDefault();onOpen(rows[active]);}
      }}/></>;
}

function CohortGrid({name,rows,mode,filter,onOpen,onInspect,canvas,pitch,compact=false}) {
  const [ref,width] = usePlotWidth(), [cursor,setCursor] = useState(0);
  const active=Math.min(cursor,rows.length-1), cols=Math.max(1,Math.floor(width/pitch));
  const step=width/cols, lines=Math.ceil(rows.length/cols), height=lines*step;
  return <div className={"viz-cohort"+(rows.length>100?" viz-cohort-wide":"")}>
    {!compact && <h3>{cohortLabel(name)} <small>{rows.length}문항</small></h3>}
    <div className="viz-cell-area" ref={ref}>{width>0 && (canvas ?
      <CanvasCells {...{rows,mode,filter,width,cols,step,height,active,onOpen,onInspect}} setActive={setCursor}/> :
      <svg className="viz-cells" width="100%" viewBox={`0 0 ${cols*tilePitch} ${lines*tilePitch}`} role="group" aria-label={(compact?"전체":cohortLabel(name))+" 문항 격자"}>
        {rows.map((row,i)=>{
          const value=row[mode] || "unknown", label=cellLabel(row,mode);
          const props=markProps(i,label,()=>onOpen(row),active,setCursor,cols);
          return <g {...props} key={keyOf(row)} className={"viz-cell"+(filter&&filter!==value?" viz-dim":"")}
            transform={`translate(${i%cols*tilePitch} ${Math.floor(i/cols)*tilePitch})`} data-tone={value}
            onPointerEnter={()=>onInspect(label)} onFocus={()=>{setCursor(i);onInspect(label);}}>
            <rect className="viz-hit-target" width={tilePitch} height={tilePitch}/>
            <Tile value={value}/>
          </g>;
        })}</svg>)}</div></div>;
}

export function QuestionMap({id,baseline,params,compare=false,overview=false,reportParent=false}) {
  const state=useReplayContent(id,"question_map",{baseline});
  const [ruler,pitch]=usePlotWidth();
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
  const from=params.get("rankFrom"), to=params.get("rankTo");
  const applied=compare && from && to && filter.value ? filter : {facet:mode,value};
  const pairParams={a:baseline,b:id,mapMode:applied.facet,mapValue:applied.facet==="answer_change"?null:applied.value,
    answerTransition:applied.facet==="answer_change"?applied.value:null};
  const cellHref=(from,to)=>href("compare",{...pairParams,rankFrom:from,rankTo:to});
  const openPair=row=>{
    const detail={compareQuestion:row.question_id,compareRepeat:row.repeat};
    navigate(href("compare",{...(compare?Object.fromEntries(params):pairParams),...detail}));
  };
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
  const rankChange = baseline && data?.common>0 && <RankSlope compact={overview} rows={applied.value ? rows.filter(r=>r[applied.facet]===applied.value) : rows}
    filterLabel={applied.value && valueLabel(applied.facet,applied.value)} onOpen={openPair} {...{cellHref,from,to}}/>;
  const comparisonNote = reportParent ? "기준 기록에 문항별 평가 없음" : baseline && data && !data.common ? "대조할 공통 문항 없음" : "";
  const subtitle = data && [mode ? `${compare?"공통 ":""}${rows.length}문항 중 ${measured}문항 평가 가능` :
    `${rows.length}문항 · 순위·판정이 기록되지 않음`, "한 칸에 한 문항과 반복 회차", comparisonNote].filter(Boolean).join(" · ");
  return <><Panel className="viz-panel question-map"><SectionHeading title={compare?"문항별 전후 전환":"문항 지도"}
    description={subtitle}>
    {overview && baseline && <Button size="small" href={compareHref}>부모와 비교</Button>}</SectionHeading>
    <span ref={ruler} className="viz-pitch" aria-hidden="true"/>
    <LoadState {...state} retry={state.reload}>문항 지도를 읽는 중입니다.</LoadState>
    {data && <>{choices.length>0 && <TabBar label="문항 지도 색 기준" value={mode} onChange={m=>choose(m,null)} options={choices.map(m=>[m,modes[m][0]])}/>}
      {mode && <ChartLegend mode={mode} counts={counts[mode]} value={value} onSelect={v=>choose(mode,v)}/>}
      {overview && groups.length>1 && <ul className="map-cohort-counts" aria-label="집단별 문항 수">
        {groups.map(([name,members])=><li key={name}>{cohortLabel(name)} {members.length}</li>)}
      </ul>}
      {overview ? <div className="viz-compact-grid">{pitch>0 && rows.length>0 && <CohortGrid compact rows={rows} pitch={pitch}
        mode={mode} filter={value} onOpen={onOpen} onInspect={setInspected} canvas={rows.length>=2000}/>}</div> :
        <div className="viz-cohorts">{pitch>0 && groups.map(([name,members])=><CohortGrid key={name || ""} name={name}
        rows={members} pitch={pitch} mode={mode} filter={value} onOpen={onOpen} onInspect={setInspected} canvas={rows.length>=2000}/>)}</div>}
      <div className="viz-map-footer"><p className="viz-inspect" aria-live="polite">{inspected ||
        "방향키로 문항을 이동하고 Enter로 상세를 엽니다."}</p>
        {overview && value && <Button size="small" href={recordTabHref(id,"questions",{...mapParams(mode,value),questionSearch:null,reading:"list"})}>
          선택한 {counts[mode][value] || 0}문항 보기</Button>}</div>
      {overview && rankChange}
    </>}</Panel>
    {compare && rankChange}
  </>;
}
