import { metricHelp } from "../lib/labels.js";

export function MetricLabel({ metric, label, detail, className = "" }) {
  const info = metricHelp(metric);
  if (!info) return <span className={className}>{label || metric}</span>;
  const name = info.tooltipLabel || info.label;
  return <button type="button" className={`metric-label ${className}`} data-tip={[info.help, detail].filter(Boolean).join(" ")}
    aria-label={`${name} 설명`} aria-describedby="shared-tooltip">
    {label || name}<svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <circle cx="8" cy="8" r="6" stroke="currentColor"/>
      <path d="M8 7v4M8 4.5v.5" stroke="currentColor" strokeWidth="1.4"/>
    </svg>
  </button>;
}
