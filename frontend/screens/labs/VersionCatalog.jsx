import { RemoteResultTools } from "../../components/remote-sync/RemoteSync.jsx";
import { Field, Select, TextInput } from "../../components/form.jsx";
import { useEffect, useState } from "react";
import { Button } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { useAsync, usePoll } from "../../lib/hooks.js";

export const VERSION_STATUS = { queued: "대기", running: "진행 중", done: "완료", failed: "실패" };

function dateBoundary(value, nextDay = false) {
  if (!value) return null;
  const date = new Date(`${value}T00:00:00`);
  if (nextDay) date.setDate(date.getDate() + 1);
  return date.toISOString();
}

export function useCatalogPaging(size) {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    if (search === query) return undefined;
    const timer = setTimeout(() => { setQuery(search); setOffset(0); }, 250);
    return () => clearTimeout(timer);
  }, [search, query]);

  function reset() {
    setSearch("");
    setQuery("");
    setOffset(0);
  }

  return { search, setSearch, query, offset, setOffset, size, reset };
}

export function CatalogPager({ offset, size, total, busy, onPage, label }) {
  if (!offset && total <= size) return null;
  return <nav className="actions" aria-label={label}>
    <Button className="btn btn-sm" disabled={busy || offset === 0} onClick={() => onPage(offset - size)}>이전</Button>
    <span className="small faint">{Math.floor(offset / size) + 1} / {Math.max(1, Math.ceil(total / size))}페이지</span>
    <Button className="btn btn-sm" disabled={busy || offset + size >= total} onClick={() => onPage(offset + size)}>다음</Button>
  </nav>;
}

export function useCatalogList(path, paging, filters, active) {
  const { query, offset, size } = paging;
  const { from, to, ...other } = filters;
  const list = useAsync((signal) => api(path, { signal, query: {
    search: query, ...other, created_after: dateBoundary(from), created_before: dateBoundary(to, true),
    offset, limit: size,
  } }), [path, query, offset, size, filters], { enabled: active });

  usePoll(list, active && list.data?.active, 2000);
  return list;
}

export function CatalogFilter({ label, options, value, onChange }) {
  return <Field label={label} inline><Select value={value} onChange={(event) => onChange(event.target.value)}>
      <option value="">전체</option>
      {options.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}
    </Select>
  </Field>;
}

const STATUS_OPTIONS = Object.entries(VERSION_STATUS).map(([name, label]) => ({ name, label }));

export function CatalogFilters({ label, placeholder, paging, filters, onFilter, children }) {
  const { status, from } = filters;
  const today=new Date();today.setHours(0,0,0,0);
  const dateValue=date=>new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,10);
  return <div className="version-catalog-filters" role="search" aria-label={label}>
    <Field label="버전 검색" className="version-catalog-search"><TextInput type="search" value={paging.search} placeholder={placeholder} maxLength={240}
      onChange={event=>paging.setSearch(event.target.value)}/></Field>
    <div className="chip-filters"><div role="group" aria-label="상태">{[['','전체'],...Object.entries(VERSION_STATUS)].map(([value,text])=><Button key={value} aria-pressed={status===value} onClick={()=>onFilter('status',value)}>{text}</Button>)}</div></div>
    <details><summary>필터 더 보기</summary><div className="inline-form catalog-extra-filters">{children}
      <div className="chip-filters" role="group" aria-label="만든 날짜">{[['','전체'],[dateValue(today),'오늘'],[dateValue(new Date(today.getTime()-6*86400000)),'7일']].map(([value,text])=><Button key={text} aria-pressed={(from || '')===value} onClick={()=>{onFilter('from',value);onFilter('to','');}}>{text}</Button>)}</div>
    </div></details>
  </div>;
}

export function VersionProgress({ record, label, retryLabel, onRetry, pageCount, syncKind }) {
  const { status, progress, error } = record;
  const total = progress?.total || pageCount;
  const completed = status === "done" ? pageCount : progress?.completed;
  const measured = total > 0 && completed != null;
  return <div className="version-catalog-progress">
    <span>{status === "done" ? "저장 완료" : progress?.message || VERSION_STATUS[status]}
      {measured && (status === "running" || status === "done") && ` · ${completed}/${total}${pageCount ? "쪽" : ""}`}</span>
    {status === "running" && <progress max={total || 1} value={measured ? completed : undefined} aria-label={label} />}
    {status === "done" && syncKind && <RemoteResultTools kind={syncKind} recordId={record.record_id} recordKind={record.kind} />}
    {status === "failed" && <>
      {error && <span className="status-text error">{error}</span>}
      {onRetry && <Button className="btn btn-quiet btn-sm" onClick={() => onRetry(record)}>{retryLabel}</Button>}
    </>}
  </div>;
}
