import { useLayoutEffect, useRef, useState } from "react";
import { Button } from "./ui.jsx";

export const valueLabels = {
  first: "1위", top5: "2–5위", top10: "6–10위", later: "10위 밖", miss: "없음",
  correct: "정답", wrong: "오답", complete: "충족", partial: "부분 충족", unmet: "미충족",
  incomplete: "미충족 · 부분 여부 미기록", corrected: "교정", answer_regressed: "회귀",
  kept_correct: "유지 정답", kept_wrong: "유지 오답", improved: "개선", regressed: "저하", same: "동일",
  unknown: "기록되지 않음",
};
export const rankBands = ["first", "top5", "top10", "later", "miss"];
export const modes = {
  rank_band: ["첫 정답 근거 순위", [...rankBands, "unknown"]],
  grade: ["답변 정오", ["correct", "wrong", "unknown"]],
  coverage: ["문맥 근거 충족", ["complete", "partial", "unmet", "incomplete", "unknown"]],
  answer_change: ["답변 전환", ["corrected", "answer_regressed", "kept_correct", "kept_wrong", "unknown"]],
  rank_change: ["순위 전환", ["improved", "regressed", "same", "unknown"]],
};
export function valueLabel(mode, value) {
  return value === "unknown" && mode === "grade" ? "미평가" : valueLabels[value] || value;
}

// The grid, legend and canvas all use the same 12-unit tile.
const dot = "M6 6h.1", plus = "M3 6H9M6 3V9", minus = "M3 6H9", cross = "M3 3L9 9M9 3L3 9";
export const glyphs = {
  first: dot, top5: minus, top10: "M3 4L6 7L9 4", later: "M3 9L9 3",
  miss: cross, unknown: "M2 7L7 2M5 10L10 5", correct: "M2 6L5 9L10 3", complete: "M2 6L5 9L10 3",
  wrong: cross, unmet: cross, incomplete: minus, partial: "M3 9L9 3",
  corrected: plus, improved: plus, answer_regressed: minus, regressed: minus,
  kept_correct: dot, kept_wrong: "M4 6H8", same: "M3 5H9M3 8H9",
};
export function Tile({value}) {
  return <><rect className="viz-tile" x=".5" y=".5" width="11" height="11" rx="2"/>
    <path className="viz-glyph" d={glyphs[value]}/></>;
}
export function ValueMark({value,dim=false}) {
  return <svg viewBox="0 0 12 12" aria-hidden="true" className={"viz-swatch"+(dim?" viz-dim":"")} data-tone={value}>
    <Tile value={value}/>
  </svg>;
}

export function ChartLegend({mode, counts, value, onSelect}) {
  return <div className="viz-legend" role="group" aria-label={modes[mode][0]+" 범례"}>
    {modes[mode][1].filter(v=>v!=="incomplete" || counts[v]).map(v=>
      <Button size="small" key={v} aria-pressed={value===v} onClick={()=>onSelect(value===v ? "" : v)}>
        <ValueMark value={v}/>{valueLabel(mode,v)} <strong>{counts[v] || 0}</strong>
      </Button>)}
  </div>;
}

export function usePlotWidth() {
  const ref = useRef(null);
  const [width,setWidth] = useState(0);
  useLayoutEffect(()=>{
    const node = ref.current;
    if (!node) return;
    const measure = () => setWidth(Math.floor(node.clientWidth));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return ()=>observer.disconnect();
  },[]);
  return [ref,width];
}

export function cursorKey(key, index, count, columns=1) {
  if (key==="Home") return 0;
  if (key==="End") return count-1;
  const delta = {ArrowRight:1, ArrowLeft:-1, ArrowDown:columns, ArrowUp:-columns}[key];
  return delta == null ? null : Math.max(0,Math.min(count-1,index+delta));
}

// One tab stop per plot. Arrow keys move actual DOM focus and expose the same tooltip as a pointer.
export function markProps(index, label, onSelect, active, setActive, columns=1) {
  return {role:"button", tabIndex:index===active?0:-1, "aria-label":label, "data-tip":label,
    "data-mark":index, onClick:onSelect, onFocus:()=>setActive(index),
    onKeyDown:event=>{
      if (event.key==="Enter" || event.key===" ") {
        event.preventDefault(); onSelect(); return;
      }
      const plot = event.currentTarget.closest("svg");
      const next = cursorKey(event.key,index,plot.querySelectorAll("[data-mark]").length,columns);
      if (next!=null) {
        event.preventDefault(); plot.querySelector(`[data-mark="${next}"]`)?.focus();
      }
    }};
}

export function rankTicks(low, high, limit=5) {
  if (low === high) return [low];
  const target = (high-low)/(limit-1);
  const power = 10 ** Math.floor(Math.log10(target));
  const step = Math.max(1,[1,2,5,10].find(n=>n*power>=target)*power);
  const ticks = [low];
  for(let rank=Math.ceil((low+1)/step)*step;rank<high;rank+=step) {
    if (rank-low>=step/2 && high-rank>=step/2) ticks.push(rank);
  }
  return [...ticks,high];
}

export function RankAxis({ticks, y, start, end, missingY, missingLabel="없음"}) {
  return <g aria-hidden="true" className="viz-axis">
    {ticks.map(t=><g key={t}><line x1={start} x2={end} y1={y(t)} y2={y(t)}/>
      <text x={start-6} y={y(t)+4} textAnchor="end">{t}위</text></g>)}
    {missingY!=null && <g><line className="viz-dashed" x1={start} x2={end} y1={missingY} y2={missingY}/>
      <text x={start-6} y={missingY+4} textAnchor="end">{missingLabel}</text></g>}
  </g>;
}
