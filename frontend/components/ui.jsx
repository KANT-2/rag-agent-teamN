/** 화면 곳곳에서 쓰는 작은 부품. 모양은 web/styles.css 의 클래스를 그대로 쓴다. */
import { createContext, useContext } from "react";

import { FriendlyError } from "./FriendlyError.jsx";

/** 화면 제목. 화면을 열면 main.jsx 가 이 제목으로 초점을 옮긴다 (ScreenTitleContext 로 ref 를 받는다). */
export const ScreenTitleContext = createContext(null);

export function ScreenTitle({ children, ...props }) {
  return <h1 ref={useContext(ScreenTitleContext)} tabIndex={-1} {...props}>{children}</h1>;
}

export function PageHeader({ title, titleLabel, eyebrow, badges, description, back, notice, actions }) {
  const Back = back?.href ? "a" : Button;
  return <header className="page-head">
    {back && <Back className="btn btn-quiet btn-sm page-back" href={back.href} onClick={back.onClick}>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m14 5-7 7 7 7"/></svg>
      {back.label}
    </Back>}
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

/** 상태 문장 (오류 또는 결과). 비어 있으면 자리만 둔다. */
export function Status({ error = null, children = null }) {
  const text = error ? (error.message || String(error)) : children;
  return <p className={error ? "status-text error" : "status-text"} role="status">{text || ""}</p>;
}

/** 불러오는 중이면 스피너와 문장, 실패하면 오류와 다시 시도 버튼. */
export function LoadState({ loading, error, retry, children }) {
  if (loading) return (
    <div className="actions load-state small faint" role="status">
      <span className="loading-skeleton" aria-hidden="true" />{children}
    </div>
  );
  if (!error) return null;
  return (
    <div className="actions load-state">
      <FriendlyError error={error} />
      <Button className="btn btn-quiet btn-sm" onClick={retry}>다시 시도</Button>
    </div>
  );
}

export function Tag({ className = "", children, ...props }) {
  return <span className={`tag ${className}`.trim()} {...props}>{children}</span>;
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

/** 막대 하나 (0~100%) */
export function Track({ pct }) {
  const value = Number.isFinite(Number(pct)) ? Math.max(0, Math.min(100, Number(pct))) : 0;
  return (
    <span className="track">
      <span className="fill" style={{ width: `${value}%` }} />
    </span>
  );
}

export function Empty({ children }) {
  return <p className="empty">{children}</p>;
}

/** 버튼: 실행 중이면 잠그고 aria-busy */
export function Button({ busy = false, className = "btn", disabled = false, type = "button", children, ...props }) {
  return (
    <button type={type} className={className} disabled={disabled || busy} aria-busy={busy ? "true" : undefined} {...props}>
      {children}
    </button>
  );
}
