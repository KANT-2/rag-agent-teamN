import { useEffect, useLayoutEffect, useRef } from "react";
import { useSearchQuery } from "../lib/search.js";
import { Field, TextInput } from "./form.jsx";
import { Pager } from "./Pager.jsx";
import { SourceDocument } from "./ParsedPage.jsx";
import { Empty, TabBar, Tag } from "./ui.jsx";

export function ReaderToolbar({ search, active, children, count }) {
  const { bind, query, setInput } = useSearchQuery(search.value);
  const lastQuery = useRef(query);

  // Keep the IME draft local. A document change or a restored URL can replace it.
  useEffect(() => { setInput(search.value); }, [search.value, setInput]);
  useEffect(() => {
    if (!active || query === lastQuery.current) return;
    lastQuery.current = query;
    if (query !== search.value) search.onChange(query);
  }, [active, query, search]);

  return <div className="reader-toolbar">
    <Field label={search.label} className="reader-search">
      <TextInput type="search" {...bind} placeholder={search.placeholder} inputMode={search.inputMode}/>
    </Field>
    {children}
    <div className="reader-count" role="status"><Tag>{count}</Tag></div>
  </div>;
}

export function ReaderHeading({ eyebrow, title, badge, meta, tabs }) {
  return <>
    <header className="reader-heading">
      <p className="eyebrow">{eyebrow}</p>
      <h3>{title}</h3><Tag>{badge}</Tag>
      <p className="evidence-source">{meta}</p>
    </header>
    {tabs && <TabBar {...tabs}/>}
  </>;
}

/** selected and onSelect use absolute indexes in the filtered list, including across pages. */
export function SourceReader({ label, items, selected, onSelect, offset, total, limit,
  emptyList, source, sourceKey, children }) {
  const list = useRef(null), detail = useRef(null), focusIndex = useRef(null);
  useLayoutEffect(() => {
    const button = list.current?.querySelector('[aria-pressed="true"]');
    if (!button) return;
    if (focusIndex.current === selected) button.focus({ preventScroll: true });
    focusIndex.current = null;
    const bounds = list.current.getBoundingClientRect(), item = button.getBoundingClientRect();
    if (item.top < bounds.top) list.current.scrollTop += item.top - bounds.top;
    else if (item.bottom > bounds.bottom) list.current.scrollTop += item.bottom - bounds.bottom;
  }, [selected, offset, items.length]);

  function move(event, index) {
    const steps = { ArrowUp: index - 1, ArrowDown: index + 1, Home: 0, End: total - 1 };
    if (!(event.key in steps)) return;
    event.preventDefault();
    const next = Math.max(0, Math.min(total - 1, steps[event.key]));
    if (next === selected) {
      list.current.querySelector('[aria-pressed="true"]')?.focus();
    } else {
      focusIndex.current = next;
      onSelect(next);
    }
  }

  function choose(event, index) {
    if (index !== selected) onSelect(index);
    if (event.detail && matchMedia("(max-width: 48em)").matches) {
      requestAnimationFrame(() => detail.current?.scrollIntoView({ block: "start" }));
    }
  }

  if (!children) return null;
  return <>
    <div className="source-reader">
      <aside className="reader-list" aria-label={label} ref={list}>
        {items.map((item, i) => <button type="button" key={item.key} className="item-option"
          aria-pressed={selected === offset + i} onKeyDown={event => move(event, offset + i)}
          onClick={event => choose(event, offset + i)}>
          <span className="item-eyebrow">{item.eyebrow}</span>
          <strong>{item.title}</strong>
          <span className="reader-item-note"><small>{item.note}</small>{item.mark}</span>
        </button>)}
        {!items.length && <Empty>{emptyList}</Empty>}
      </aside>
      <article className="reader-detail" ref={detail}>{children}</article>
      <aside className="reader-original" aria-label="대조 원문">
        {source?.sourceFile ? <SourceDocument key={sourceKey ?? source.sourceFile} {...source}/>
          : <Empty>이 파일에는 원문 연결 정보가 없습니다.</Empty>}
      </aside>
    </div>
    <Pager offset={offset} total={total} limit={limit} onChange={onSelect}/>
  </>;
}
