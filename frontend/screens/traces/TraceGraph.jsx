import { useId, useMemo } from "react";
import { fmtMs, fmtShort } from "../../lib/format.js";
import { useWidth } from "../../lib/hooks.js";
import { stageLabel, statusLabel } from "../../lib/labels.js";
import { traceFlow, traceTotalNames } from "./trace-flow.js";

function summarize(stages, flow, totals) {
  const nodes = new Map();
  const elapsed = new Map();
  stages.forEach((stage, index) => {
    const name = stage.stage_name;
    const code = flow.grouped.has(name) ? "__other" : name;
    const duration = Number(stage.duration_ms) || 0;
    const prior = nodes.get(code);
    if (prior) {
      prior.duration += duration;
      prior.count += 1;
      prior.error ||= stage.status === "error";
      prior.cached &&= stage.cache_hit === 1;
      prior.saved += stage.cache_saved_ms || 0;
    } else {
      nodes.set(code, { duration, index, count: 1, error: stage.status === "error", cached: stage.cache_hit === 1, saved: stage.cache_saved_ms || 0 });
    }
    if (duration > 0 && !totals.has(name)) elapsed.set(name, (elapsed.get(name) || 0) + duration);
  });
  const slowest = [...elapsed].reduce((best, item) => !best || item[1] > best[1] ? item : best, null)?.[0];
  const total = nodes.get(flow.root)?.duration || [...elapsed.values()].reduce((sum, duration) => sum + duration, 0);
  return { nodes, total, slowest: flow.grouped.has(slowest) ? "__other" : slowest };
}

export function TraceGraph({ stages, selected, onSelect, operatorLabel }) {
  const [ref, width] = useWidth();
  const markerId = useId();
  const result = useMemo(() => {
    const totals = traceTotalNames(stages);
    const flow = traceFlow(stages, totals);
    return { flow, ...summarize(stages, flow, totals) };
  }, [stages]);
  const { flow, nodes, total, slowest } = result;
  const cols = Math.max(1, ...flow.nodes.map((item) => item.col + 1));
  const w = Math.max(width, cols * 96);
  const slot = (w - 4) / cols;
  const nodeW = Math.min(132, slot - 22);
  const nodeH = 58;
  const rows = flow.recorded ? Math.max(1, ...flow.nodes.map((item) => item.rows))
    : flow.nodes.some((item) => item.row !== "mid") ? 2 : 1;
  const top = 6;
  const gap = 16;
  const bottom = top + (rows - 1) * (nodeH + gap);
  const h = bottom + nodeH + 6;
  const positions = new Map(flow.nodes.map((item) => [item.code, {
    x: 2 + item.col * slot + (slot - nodeW) / 2,
    y: typeof item.row === "number" ? top + ((rows - item.rows) / 2 + item.row) * (nodeH + gap)
      : item.row === "top" ? top : item.row === "bottom" ? bottom : (top + bottom) / 2,
  }]));
  const selectedName = stages[selected]?.stage_name;
  const target = flow.grouped.has(selectedName) ? "__other" : selectedName;
  return <>
    <div ref={ref} id="trace-graph" className="chart trace-graph" role="region" tabIndex={0} aria-label="파이프라인 흐름도">
      {flow.nodes.length ? <svg width={w} height={h} role="group" aria-label="파이프라인 흐름">
        <defs>{["arrow", "ghost"].map((kind) => <marker key={kind} id={`${markerId}-${kind}`}
          viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
          <path className={kind === "ghost" ? "arrow ghost" : "arrow"} d="M0,0 L8,4 L0,8 Z" />
        </marker>)}</defs>
        {flow.edges.map(([from, to]) => {
          const a = positions.get(from);
          const b = positions.get(to);
          const x1 = a.x + nodeW;
          const y1 = a.y + nodeH / 2;
          const x2 = b.x - 2;
          const y2 = b.y + nodeH / 2;
          const mid = (x1 + x2) / 2;
          const live = nodes.has(from) && nodes.has(to);
          return <path key={`${from}-${to}`} className={live ? "edge" : "edge ghost"}
            d={`M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`} markerEnd={`url(#${markerId}-${live ? "arrow" : "ghost"})`} />;
        })}
        {flow.nodes.map(({ code, label }) => {
          const node = nodes.get(code);
          const { x, y } = positions.get(code);
          const share = total && node ? Math.min(1, node.duration / total) : 0;
          const slow = code === slowest;
          const name = label || stageLabel(code, operatorLabel);
          const status = node && statusLabel(node.error ? "error" : stages[node.index].status);
          const pick = node ? () => onSelect(node.index) : undefined;
          const details = node ? [`${name} (${code === "__other" ? [...flow.grouped].join(", ") : code})`,
            `${status} · ${fmtMs(node.duration)} · 전체의 ${Math.round(share * 100)}%`,
            slow && "가장 오래 걸린 단계", node.cached && `캐시 적중 · 약 ${fmtShort(node.saved)} 절약`].filter(Boolean).join("\n")
            : `${name} · 이번 실행에서 쓰지 않은 단계`;
          const css = ["trace-node", !node && "ghost", node?.error && "err", slow && "slow", node?.cached && "cached",
            target === code && "selected"].filter(Boolean).join(" ");
          return <g key={code} className={css} data-code={code} data-tip={details} tabIndex={node ? 0 : undefined}
            role={node ? "button" : undefined} aria-label={node ? `${name}, ${status}, ${fmtMs(node.duration)}` : undefined}
            aria-pressed={node ? target === code : undefined} onClick={pick} onKeyDown={node ? (e) => {
              if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); }
            } : undefined}>
            <rect className="node-box" x={x} y={y} width={nodeW} height={nodeH} rx={6} />
            <text className="n-label" x={x + 9} y={y + 19} fontSize={nodeW < 88 ? 11 : 12}>{node?.error ? "× " : ""}{name}</text>
            <text className="n-sub" x={x + 9} y={y + 36}>{node ? `${fmtShort(node.duration)}${node.count > 1 ? ` · ${node.count}회` : ""}` : "안 씀"}</text>
            {node?.cached && <text className="n-cache" x={x + nodeW - 7} y={y + 14} textAnchor="end">캐시</text>}
            {node && <>
              <rect className="share-bg" x={x + 9} y={y + nodeH - 12} width={nodeW - 18} height={4} rx={2} />
              <rect className="share" x={x + 9} y={y + nodeH - 12} width={Math.max(1.5, (nodeW - 18) * share)} height={4} rx={2} />
            </>}
          </g>;
        })}
      </svg> : <p className="chart-empty">단계 기록이 없습니다.</p>}
    </div>
    {width > 0 && w > width && <p id="trace-scroll-hint" className="small faint">가로로 스크롤해 나머지 단계를 볼 수 있습니다.</p>}
  </>;
}
