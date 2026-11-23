/** 화면 곳곳에서 쓰는 작은 부품. 모양은 web/styles.css 의 클래스를 그대로 쓴다. */
import { useState } from "react";

import { statusClass, statusLabel } from "../lib/labels.js";

/** 상태 문장 (오류·불러오는 중). 비어 있으면 자리만 둔다. */
export function Status({ error = null, loading = false, children = null, id }) {
  const text = error ? (error.message || String(error)) : children;
  const cls = ["status-text", error ? "error" : "", loading && !error ? "loading" : ""].filter(Boolean).join(" ");
  return <p id={id} className={cls} role="status">{text || ""}</p>;
}

/** 내용이 준비될 때까지 스피너를 보여 주는 영역 (aria-busy). */
export function Loading({ busy, as: Tag = "div", className = "", children, ...props }) {
  return (
    <Tag className={`${className} ${busy ? "is-loading" : ""}`.trim()} aria-busy={busy ? "true" : undefined} {...props}>
      {children}
    </Tag>
  );
}

export function LoadState({ loading, error, retry, children }) {
  if (loading) return (
    <div className="actions small faint" role="status">
      <span className="job-spinner" aria-hidden="true" />{children}
    </div>
  );
  if (!error) return null;
  return (
    <div className="actions">
      <Status error={error} />
      <Button className="btn btn-quiet btn-sm" onClick={retry}>다시 시도</Button>
    </div>
  );
}

export function Tag({ className = "", children, ...props }) {
  return <span className={`tag ${className}`.trim()} {...props}>{children}</span>;
}

export function StatusTag({ status, label = null }) {
  if (!status) return null;
  return <Tag className={statusClass(status)}>{label || statusLabel(status)}</Tag>;
}

/** 이름 | 값 한 줄 */
export function KvRow({ label, value }) {
  return (
    <div className="kv-row">
      <span>{label}</span>
      <span>{value === null || value === undefined || value === "" ? "-" : value}</span>
    </div>
  );
}

export function KvList({ rows, className = "kv-list" }) {
  return (
    <div className={className}>
      {rows.filter(Boolean).map(([label, value]) => <KvRow key={label} label={label} value={value} />)}
    </div>
  );
}

/** 막대 하나 (0~100%) */
export function Track({ pct, className = "", tip = null }) {
  return (
    <span className="track" data-tip={tip || undefined}>
      <span className={`fill ${className}`.trim()} style={{ width: `${Math.max(0, Math.min(100, pct))}%` }} />
    </span>
  );
}

/** 눌러서 펼치는 긴 본문 */
export function ExpandableText({ text, className = "row-body" }) {
  const [open, setOpen] = useState(false);
  return (
    <p className={`${className} ${open ? "open" : ""}`.trim()} tabIndex={0} title="눌러서 펼치기/접기"
       onClick={() => setOpen(!open)} onKeyDown={(e) => { if (e.key === "Enter") setOpen(!open); }}>
      {text}
    </p>
  );
}

/**
 * 목록 한 줄: 순위 · 제목(링크) · 오른쪽 값(상태 태그 등) · 설명 · 막대 · 본문.
 * aside 대신 status 를 주면 상태 태그를 붙인다.
 */
export function Row({ rank = null, title, href = null, tip = null, status = null, aside = null, meta = null,
  bar = null, body = null, extra = null, children = null, id }) {
  const Title = href ? "a" : "span";
  return (
    <li id={id} className={`row ${rank === null ? "no-rank" : ""}`.trim()}>
      {rank !== null && <span className="row-rank">{rank}</span>}
      <div className="row-main">
        <div className="row-head">
          <Title className="row-title" href={href || undefined} data-tip={tip || title}>{title}</Title>
          {status ? <StatusTag status={status} /> : aside}
        </div>
        {meta && <div className="row-meta">{meta}</div>}
        {extra}
        {bar && <Track pct={bar.pct} className={bar.className} tip={bar.tip} />}
        {body && <ExpandableText text={body} />}
        {children}
      </div>
    </li>
  );
}

/** 1~10위 중 첫 정답 위치 */
export function RankStrip({ rank }) {
  const miss = rank === null || rank === undefined || rank > 10;
  return (
    <span className="rank-cell" data-tip={rank ? `첫 정답 ${rank}위` : "10위 안에 정답 없음"}>
      <span className="rank-strip" aria-hidden="true">
        {Array.from({ length: 10 }, (_, i) => <i key={i} className={miss ? "miss" : (i + 1 === rank ? "hit" : "")} />)}
      </span>
      <span className="mono">{rank ? `#${rank}` : "–"}</span>
    </span>
  );
}

/** 고르는 목록 (왼쪽 목록 → 오른쪽 상세). items: [{key, label, meta, bar, error}] */
export function SelectableList({ items, current, onSelect, label, className = "file-list" }) {
  return (
    <ul className={className} aria-label={label}>
      {items.map(({ key, label: text, meta, bar, error }) => (
        <li key={key}>
          <button type="button" className={error ? "has-error" : undefined}
                  aria-current={key === current ? "true" : undefined} onClick={() => onSelect(key)}>
            {text}
            {meta && <small>{meta}</small>}
            {bar && (
              <span className="mini" data-tip={bar.tip || undefined}>
                <Track pct={bar.pct} />
                <span>{bar.text}</span>
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** 이전 · n / 전체 · 다음 */
export function Pager({ offset, limit, total, onChange, label = "쪽 이동" }) {
  if (total <= limit && offset === 0) return null;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(1, Math.ceil(total / limit));
  return (
    <nav className="pagination" aria-label={label}>
      <button type="button" className="btn btn-quiet btn-sm" disabled={offset === 0}
              onClick={() => onChange(Math.max(0, offset - limit))}>이전</button>
      <span className="small faint">{page} / {pages}</span>
      <button type="button" className="btn btn-quiet btn-sm" disabled={offset + limit >= total}
              onClick={() => onChange(offset + limit)}>다음</button>
    </nav>
  );
}

export function Empty({ children, className = "empty" }) {
  return <p className={className}>{children}</p>;
}

/** 버튼: 실행 중이면 잠그고 aria-busy */
export function Button({ busy = false, className = "btn", disabled = false, type = "button", children, ...props }) {
  return (
    <button type={type} className={className} disabled={disabled || busy} aria-busy={busy ? "true" : undefined} {...props}>
      {children}
    </button>
  );
}

/** <input list="…"> 에 붙이는 모델 후보 (OpenAI 모델 목록) */
export function ModelOptions({ id, data, kind = "generation" }) {
  const options = (kind === "embedding" ? data?.embedding_options : data?.options) || [];
  return <datalist id={id}>{options.map((m) => <option key={m} value={m} />)}</datalist>;
}
