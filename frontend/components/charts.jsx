/** 그래프: 세로 막대, 가로 막대, A/B 막대, 단계 워터폴. 숫자 축은 0 부터. */
import { useRef, useState } from "react";

import { fmtMs, fmtRatio, fmtShort } from "../lib/format.js";
import { useWidth } from "../lib/hooks.js";
import { stageLabel } from "../lib/labels.js";

function niceScale(max, count = 4) {
  if (!(max > 0)) return { top: 1, step: 0.25 };
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((st) => st >= raw);
  return { top: Math.ceil(max / step) * step, step };
}

/**
 * 세로 막대 그래프. items: [{ value, err, tip, onClick }]
 * 막대를 누를 수 있으면 그래프 전체가 Tab 정지점 하나이고, 막대 사이는 화살표 키로 옮긴다.
 */
export function ColumnChart({ items, label = "", fmt = fmtShort, height = 150 }) {
  const [ref, width] = useWidth();
  const [focus, setFocus] = useState(items.length - 1);
  const bars = useRef([]);
  if (!items.length) return <div className="chart-empty">표시할 데이터가 없습니다.</div>;
  const clickable = items.some((it) => it.onClick);
  const padL = 44, padT = 14, padB = 6;
  const base = height - padB;
  const { top, step } = niceScale(Math.max(...items.map((i) => Number(i.value) || 0)));
  const y = (v) => padT + (base - padT) * (1 - v / top);
  const slot = width > padL ? (width - padL) / items.length : 0;
  const bw = Math.max(3, Math.min(24, slot * 0.62));
  const ticks = [];
  for (let t = 0; t <= top + step / 2; t += step) ticks.push(t);

  const onKey = (event, i, it) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      it.onClick?.();
      return;
    }
    const next = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: items.length - 1 }[event.key];
    if (next === undefined || next < 0 || next >= items.length) return;
    event.preventDefault();
    setFocus(next);
    bars.current[next]?.focus();
  };

  return (
    <div ref={ref} className="chart">
      {width > 0 && (
        <svg width={width} height={height} role="group"
             aria-label={`${label}${clickable ? " (화살표 키로 막대 이동, Enter로 열기)" : ""}`}>
          {ticks.map((t) => (
            <g key={t}>
              <line className={t === 0 ? "axis" : "grid"} x1={padL} x2={width} y1={y(t)} y2={y(t)} />
              <text className="tick" x={padL - 8} y={y(t) + 3.5} textAnchor="end">{fmt(t)}</text>
            </g>
          ))}
          {items.map((it, i) => {
            const v = Math.max(0, Number(it.value) || 0);
            const x = padL + slot * i + (slot - bw) / 2;
            const yv = Math.min(y(v), base - 1);
            const r = Math.min(4, bw / 2, base - yv);
            const tip = it.tip || fmt(v);
            return (
              <g key={i} className="col" ref={(node) => { bars.current[i] = node; }}
                 tabIndex={it.onClick ? (i === focus ? 0 : -1) : undefined} role={it.onClick ? "button" : undefined}
                 aria-label={it.onClick ? tip.replace(/\n/g, ", ") : undefined} data-tip={tip}
                 onClick={it.onClick} onKeyDown={it.onClick ? (e) => onKey(e, i, it) : undefined}>
                <rect className="hit" x={padL + slot * i} y={padT} width={slot} height={base - padT} />
                <path className={`bar ${it.err ? "err" : ""}`}
                      d={`M${x},${base} V${yv + r} Q${x},${yv} ${x + r},${yv} H${x + bw - r} Q${x + bw},${yv} ${x + bw},${yv + r} V${base} Z`} />
                {it.err && <text className="tick" x={x + bw / 2} y={yv - 4} textAnchor="middle" fill="var(--crit-text)">×</text>}
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}

function BarRow({ onClick, tip, wide, children }) {
  const props = { className: `hbar ${wide ? "wide-label" : ""}`.trim(), "data-tip": tip };
  return onClick
    ? <button type="button" {...props} onClick={onClick} style={{ background: "none", border: 0, textAlign: "left", cursor: "pointer", width: "calc(100% + 8px)" }}>{children}</button>
    : <div {...props}>{children}</div>;
}

const pct = (value, max) => (max > 0 && value !== null && value !== undefined
  ? Math.max(0, Math.min(100, (Number(value) || 0) / max * 100)) : 0);

/** 가로 막대 한 줄: 이름 | 막대 | 값 */
export function HBar({ label, value, max, text = null, tip = null, className = "", wide = false, onClick = null }) {
  return (
    <BarRow onClick={onClick} wide={wide} tip={tip || `${label}: ${text ?? value}`}>
      <span className="lbl">{label}</span>
      <span className="track"><span className={`fill ${className}`.trim()} style={{ width: `${pct(value, max)}%` }} /></span>
      <span className="val">{text ?? String(value)}</span>
    </BarRow>
  );
}

/** A/B 두 값을 한 줄에 겹쳐 그리는 막대 */
export function PairBar({ label, a, b, max, fmt = fmtRatio, tip = null, extra = null, wide = false, onClick = null }) {
  return (
    <BarRow onClick={onClick} wide={wide} tip={tip || `${label}\nA ${fmt(a)}  ·  B ${fmt(b)}`}>
      <span className="lbl">{label}</span>
      <span className="track pair">
        <span className="fill" style={{ width: `${pct(a, max)}%` }} />
        <span className="fill b" style={{ width: `${pct(b, max)}%` }} />
      </span>
      <span className="val pair"><span>{fmt(a)}</span>{extra || <span className="faint">{fmt(b)}</span>}</span>
    </BarRow>
  );
}

/**
 * 단계 워터폴. stages: [{ key, label, ms, start?, depth?, err?, cache?, tip? }]
 * 시작 시각이 모두 있으면 실제 위치에, 없으면 순서대로 이어 붙인다.
 * onSelect 를 주면 줄을 눌러 고를 수 있다. collapseAfter 개보다 많으면 나머지는 펼쳐 본다.
 */
export function Waterfall({ stages, selected = null, onSelect = null, scaleTotal = null, className = "",
  fillClass = "", collapseAfter = 0 }) {
  const [expanded, setExpanded] = useState(false);
  if (!stages.length) return <div className="chart-empty">단계 기록이 없습니다.</div>;
  const timed = stages.every((st) => Number.isFinite(st.start));
  let cursor = 0;
  const spans = stages.map((st) => {
    const ms = Number(st.ms) || 0;
    const start = timed ? st.start : cursor;
    cursor += ms;
    return { start, ms };
  });
  const total = Math.max(scaleTotal || 0, ...spans.map((sp) => sp.start + sp.ms));
  const hideFrom = collapseAfter && stages.length > collapseAfter + 3 && !expanded ? collapseAfter : stages.length;
  const Row = onSelect ? "button" : "div";
  return (
    <div className={`waterfall ${className}`.trim()} role={onSelect ? undefined : "list"}>
      {stages.slice(0, hideFrom).map((st, idx) => {
        const { start, ms } = spans[idx];
        const left = Math.min(total > 0 ? start / total * 100 : 0, 99.4);
        const width = Math.min(total > 0 ? Math.max(0.6, ms / total * 100) : 0.6, 100 - left);
        const parent = st.depth === 0 && stages.length > 1 && timed;
        return (
          <Row key={st.key ?? idx} type={onSelect ? "button" : undefined} role={onSelect ? undefined : "listitem"}
               className={`wf-row ${st.err ? "err" : ""}`.trim()}
               aria-current={onSelect && (st.key ?? idx) === selected ? "true" : undefined}
               data-tip={st.tip || `${st.label}\n${fmtMs(ms)} (${total ? Math.round(ms / total * 100) : 0}%)`}
               onClick={onSelect ? () => onSelect(st.key ?? idx) : undefined}>
            <span className="lbl" style={st.depth ? { paddingLeft: st.depth * 12 } : undefined}>
              {st.err ? "× " : ""}{st.label}{st.cache && <span className="cache-badge">캐시</span>}
            </span>
            <span className="track">
              <span className={`fill ${fillClass} ${parent ? "parent" : ""}`.trim()} style={{ left: `${left}%`, width: `${width}%` }} />
            </span>
            <span className="val">{fmtShort(ms)}</span>
          </Row>
        );
      })}
      {hideFrom < stages.length && (
        <button type="button" className="btn btn-quiet btn-sm wf-more" onClick={() => setExpanded(true)}>
          나머지 {stages.length - hideFrom}개 단계 보기
        </button>
      )}
      <div className="wf-axis" aria-hidden="true">
        <span />
        <span><span>0</span><span>{fmtShort(total / 2)}</span><span>{fmtShort(total)}</span></span>
        <span />
      </div>
    </div>
  );
}

/** 실행 결과의 stage_timings_ms → 워터폴 입력. rag_pipeline 같은 전체 구간은 맨 위 상위 막대로 둔다. */
export function timingsToStages(timings, cacheMap = {}) {
  const entries = Object.entries(timings || {}).map(([code, ms]) => {
    const c = cacheMap?.[code];
    const cacheNote = c?.hit ? `\n캐시 적중 · 약 ${fmtShort(c.saved_ms || 0)} 절약` : (c && c.hit === false ? "\n캐시 미적중" : "");
    return { key: code, label: stageLabel(code), ms: Number(ms) || 0, cache: c?.hit === true,
      tip: `${stageLabel(code)} (${code})\n${fmtMs(ms)}${cacheNote}` };
  });
  const childSum = (skip) => entries.filter((e) => e !== skip).reduce((sum, e) => sum + e.ms, 0);
  const parent = entries.find((e) => e.key === "rag_pipeline")
    || entries.find((e) => entries.length > 2 && e.ms >= childSum(e) * 0.95);
  if (!parent) return entries;
  let cursor = 0;
  const children = entries.filter((e) => e !== parent).map((e) => {
    const st = { ...e, start: cursor, depth: 1 };
    cursor += e.ms;
    return st;
  });
  return [{ ...parent, start: 0, depth: 0 }, ...children];
}
