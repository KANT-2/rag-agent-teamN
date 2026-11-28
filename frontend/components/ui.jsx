/** 화면 곳곳에서 쓰는 작은 부품. 모양은 web/styles.css 의 클래스를 그대로 쓴다. */
import { createContext, useContext, useLayoutEffect, useRef } from "react";

import { Button } from "./Button.jsx";
import { FriendlyError } from "./FriendlyError.jsx";

export { Button };

/** 화면 제목. 화면을 열면 main.jsx 가 이 제목으로 초점을 옮긴다 (ScreenTitleContext 로 ref 를 받는다). */
export const ScreenTitleContext = createContext(null);

export function ScreenTitle({ children, ...props }) {
  return <h1 ref={useContext(ScreenTitleContext)} tabIndex={-1} {...props}>{children}</h1>;
}

export function PageHeader({ title, titleLabel, eyebrow, badges, description, back, notice, actions }) {
  return <header className="page-head">
    {back && <Button variant="ghost" size="small" className="page-back" href={back.href} onClick={back.onClick}>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m14 5-7 7 7 7"/></svg>
      {back.label}
    </Button>}
    {notice}
    <div className="page-heading">
      {eyebrow && <p className="eyebrow">{eyebrow}</p>}
      {badges && <div className="title-tags">{badges}</div>}
      <ScreenTitle aria-label={titleLabel}>{title}</ScreenTitle>
      {description && <p className="page-description">{description}</p>}
    </div>
    {actions && <div className="actions page-actions">{actions}</div>}
  </header>;
}

export function Panel({ as: Element = "section", stack = false, className = "", ...props }) {
  return <Element className={`panel ${stack ? "panel-stack " : ""}${className}`.trim()} {...props}/>;
}

export function SectionHeading({ title, id, eyebrow, description, children }) {
  return <div className="panel-heading">
    <div>
      {eyebrow && <p className="eyebrow">{eyebrow}</p>}
      <h2 id={id}>{title}</h2>
      {description && <p className="section-description">{description}</p>}
    </div>
    {children}
  </div>;
}

export function TabBar({ label, options, value, onChange, navigation = false, className = "" }) {
  const bar = useRef(null);
  useLayoutEffect(() => {
    const node = bar.current;
    if (!node) return;
    // Only scroll the bar. Changing a nested view must preserve the reader's vertical position.
    const reveal = () => {
      const active = node.querySelector('[aria-current="page"], [aria-pressed="true"]');
      if (!active || node.scrollWidth <= node.clientWidth) return;
      const bounds = node.getBoundingClientRect(), item = active.getBoundingClientRect();
      if (item.left < bounds.left) node.scrollLeft += item.left - bounds.left;
      else if (item.right > bounds.right) node.scrollLeft += item.right - bounds.right;
    };
    reveal();
    const observer = new ResizeObserver(reveal);
    observer.observe(node);
    for (const button of node.children) observer.observe(button);
    return () => observer.disconnect();
  }, [value, options.length]);

  const Group = navigation ? "nav" : "div";
  if (!options.length) return null;
  return <Group ref={bar} className={`tab-bar ${className}`.trim()} role={navigation ? undefined : "group"} aria-label={label}>
    {options.map(([key, text, count]) => <button type="button" key={String(key)}
      aria-current={navigation && key === value ? "page" : undefined}
      aria-pressed={navigation ? undefined : key === value} onClick={() => onChange(key)}>
      {text}{count != null && <span className="tab-count">{count}</span>}
    </button>)}
  </Group>;
}

/** 상태 문장 (오류 또는 결과). 비어 있으면 자리만 둔다. */
export function Status({ error = null, children = null }) {
  if (error) return <FriendlyError><p>{error.message || String(error)}</p></FriendlyError>;
  return <p className="status-text" role="status">{children}</p>;
}

export function Loading({ children, className = "" }) {
  return <div className={`load-state ${className}`.trim()} role="status">
    <span className="loading-skeleton" aria-hidden="true"/><span>{children}</span>
  </div>;
}

/** 불러오는 중이면 스피너와 문장, 실패하면 오류와 다시 시도 버튼. */
export function LoadState({ loading, error, retry, children }) {
  if (loading) return <Loading>{children}</Loading>;
  if (!error) return null;
  return <FriendlyError error={error} actions={
    retry && <Button size="small" onClick={retry}>다시 시도</Button>
  }/>;
}

export function Table({ className = "", scrollClassName = "", busy, children }) {
  return <div className={`table-scroll ${scrollClassName}`.trim()} aria-busy={busy}>
    <table className={`data-table ${className}`.trim()}>{children}</table>
  </div>;
}

export function Tag({ tone = "neutral", className = "", children, ...props }) {
  return <span className={`tag tag-${tone} ${className}`.trim()} {...props}>{children}</span>;
}

/** 이름 | 값 한 줄 */
function KvRow({ label, value }) {
  return (
    <div className="kv-row">
      <span>{label}</span>
      <span>{value === null || value === undefined || value === "" ? "-" : value}</span>
    </div>
  );
}

export function KvList({ rows }) {
  return (
    <div className="kv-list">
      {rows.filter(Boolean).map(([label, value]) => <KvRow key={label} label={label} value={value} />)}
    </div>
  );
}

/** The measured value and optional threshold use the same scale as the adjacent number. */
export function Track({ value, max = 100, threshold, before = false, className = "" }) {
  const percent = n => Number.isFinite(n) && max > 0 ? Math.max(0, Math.min(100, n / max * 100)) : 0;
  const marker = percent(threshold);
  return <svg className={`track ${className}`.trim()} viewBox="0 0 100 1" preserveAspectRatio="none" aria-hidden="true">
    <rect className={before ? "before" : "after"} width={percent(value)} height="1"/>
    {threshold != null && <line className="token-threshold" x1={marker} x2={marker} y1="0" y2="1" vectorEffect="non-scaling-stroke"/>}
  </svg>;
}

export function Empty({ children, className = "" }) {
  return <div className={`empty-state ${className}`.trim()}>{children}</div>;
}
