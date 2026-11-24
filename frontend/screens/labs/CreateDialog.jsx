/** 새 파싱·청킹·임베딩·검색 대화상자가 함께 쓰는 부품: 입력 버전 고르기, 같은 설정의 기존 버전 찾기, 아래 버튼 줄. */
import { useState } from "react";
import { Button, Empty, LoadState } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { fmtTime } from "../../lib/format.js";
import { useAsync } from "../../lib/hooks.js";
import { CatalogFilter, CatalogPager, useCatalogPaging } from "./VersionCatalog.jsx";

/** 입력을 바꾼 뒤 이만큼 멈추면 같은 설정의 기존 버전을 찾는다 (ms) */
const MATCH_DELAY = 250;

/**
 * 같은 입력·설정으로 저장된 버전 찾기: POST {path}/matches.
 * data.selected 가 있으면 그 버전을 다시 열 수 있다. body 가 바뀔 때마다 잠깐 기다렸다가 묻는다.
 */
export function useMatches(path, body, enabled) {
  return useAsync(async (signal) => {
    await new Promise((resolve) => setTimeout(resolve, MATCH_DELAY));
    signal.throwIfAborted();
    return api(`${path}/matches`, { method: "POST", body, signal });
  }, [path, JSON.stringify(body ?? null)], { enabled: Boolean(enabled), keep: false });
}

/** 대화상자 아래 버튼 줄: 취소 · (설정 저장) · 기존 버전 열기 · 시작/다시 실행 */
export function CreateDialogFooter({ formId, onClose, existing, onOpen, openLabel = "기존 버전 열기",
  startLabel, rerunLabel, busy, disabled, children = null }) {
  return <>
    <Button className="btn btn-quiet" onClick={onClose}>취소</Button>
    {children}
    {existing && <Button onClick={() => onOpen(existing)}>{openLabel}</Button>}
    <Button type="submit" form={formId} className="btn btn-primary" busy={busy} disabled={disabled}>
      {existing ? rerunLabel : startLabel}
    </Button>
  </>;
}

const keyOf = (record) => record && `${record.kind}:${record.record_id}:${record.filename ?? ""}`;

/**
 * 완료된 버전 하나 고르기 (검색·필터·쪽 이동).
 * stage: /data/versions/{stage}, label: '파싱'·'청킹'…, filter: { name, label, options(data) } 추가 필터,
 * describe(record) → { title, summary }, sameFile: 같은 버전이라도 문서까지 맞아야 고른 것으로 본다.
 */
export function VersionPicker({ stage, label, legend = null, placeholder, query = {}, filter = null, sameFile = false,
  name, optionClass = "chunk-source-option", selected, onSelect, describe, path = null, multiple = false }) {
  const paging = useCatalogPaging(6);
  const [filterValue, setFilterValue] = useState("");
  const { offset, size } = paging;
  const list = useAsync((signal) => api(path || `/data/versions/${stage}`, { signal, query: {
    status: "done", ...query, search: paging.query, ...(filter ? { [filter.name]: filterValue } : {}), offset, limit: size,
  } }), [path, stage, JSON.stringify(query), paging.query, filterValue, offset], { keep: false });
  const records = list.data?.records || [];
  const isSelected = (record) => multiple ? selected.some((item) => keyOf(item) === keyOf(record)) : (sameFile ? keyOf(record) === keyOf(selected)
    : record.kind === selected?.kind && record.record_id === selected?.record_id);
  const Wrapper = legend ? "fieldset" : "div";

  return <Wrapper className={legend ? "form-stack chunk-source-picker" : "form-stack"}>
    {legend && <legend>{legend}</legend>}
    <div className="inline-form version-catalog-filters" role="search" aria-label={`입력 ${label} 버전 검색`}>
      <label className="inline-label version-catalog-search">{label} 버전 검색
        <input type="search" placeholder={`별칭, ${placeholder}`} maxLength={240} value={paging.search}
          onKeyDown={(event) => { if (event.key === "Enter" && !event.nativeEvent.isComposing) event.preventDefault(); }}
          onChange={(event) => paging.setSearch(event.target.value)} />
      </label>
      {filter && <CatalogFilter label={filter.label} value={filterValue} options={filter.options(list.data) || []} onChange={(value) => {
        setFilterValue(value);
        paging.setOffset(0);
      }} />}
    </div>
    {!multiple && selected && <p className="small version-picker-selection">선택한 {label} 버전 · {selected.alias && `${selected.alias} · `}{selected.filename && `${selected.filename} · `}
      <code>{selected.version || selected.record_id}</code></p>}
    <LoadState loading={list.loading} error={list.error} retry={list.reload}>완료된 {label} 버전을 불러오는 중입니다.</LoadState>
    {list.data && !records.length && <Empty>선택할 {label} 버전이 없습니다.</Empty>}
    {records.length > 0 && <ul className="rows version-picker-options">
      {records.map((record) => {
        const { title, summary } = describe(record);
        return <li key={keyOf(record)}>
          <label className={optionClass}>
            <input type={multiple ? "checkbox" : "radio"} name={name} checked={isSelected(record)} onChange={() => onSelect(record)} />
            <span><strong>{record.alias || title}</strong>{record.alias && <span>{title}</span>}<code>{record.version || record.record_id}</code>
              {summary && <span className="small faint">{summary}</span>}</span>
          </label>
        </li>;
      })}
    </ul>}
    <CatalogPager offset={offset} size={size} total={list.data?.total || 0} busy={list.loading} onPage={paging.setOffset}
      label={`${label} 버전 선택 페이지`} />
  </Wrapper>;
}

/** 버전 목록 한 줄의 부가 설명: 항목들을 ' · ' 로 잇고 만든 시각을 붙인다 */
export const versionSummary = (record, ...parts) =>
  [...parts, record.created_at && fmtTime(record.created_at)].filter(Boolean).join(" · ");
