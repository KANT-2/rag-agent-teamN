/** PDF·청킹·임베딩·검색 화면이 함께 쓰는 버전 목록: 필터·쪽 이동·새로 만들기 대화상자·주소의 선택 버전. */
import { useId, useState } from "react";
import { Button, Empty, LoadState } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { setRouteParams } from "../../lib/router.js";
import { CatalogFilters, CatalogPager, useCatalogList, useCatalogPaging } from "./VersionCatalog.jsx";

/**
 * const catalog = useLabCatalog("/data/versions/pdf", { parser: "", status: "", from: "", to: "" }, active)
 * creating: 열려 있는 '새로 만들기' 대화상자의 초기값 (null 이면 닫힘)
 */
export function useLabCatalog(path, initialFilters, active) {
  const [filters, setFilters] = useState(initialFilters);
  const [creating, setCreating] = useState(null);
  const paging = useCatalogPaging(12);
  const list = useCatalogList(path, paging, filters, active);
  return {
    path, filters, paging, list, creating, setCreating,
    records: list.data?.records || [],
    total: list.data?.total || 0,
    filter(name, value) {
      setFilters((prior) => ({ ...prior, [name]: value }));
      paging.setOffset(0);
    },
    /** 대화상자를 닫고 주소에 고른 버전을 남긴다 (결과 대화상자가 열린다) */
    open(route) {
      setCreating(null);
      setRouteParams(route);
    },
    /** 새 버전을 대기열에 넣었으면 필터를 지우고 첫 쪽부터 다시 받는다 */
    queued() {
      setCreating(null);
      setFilters(initialFilters);
      paging.reset();
      list.reload();
    },
  };
}

/** 주소의 version·kind 가 이 화면에서 열 수 있는 결과면 { id, kind } */
export function routeVersion(params, kinds, defaultKind) {
  const id = params.get("version");
  const kind = params.get("kind") || defaultKind;
  return id && kinds.has(kind) ? { id, kind } : null;
}

/** 목록 블록: 제목·개수, 필터, 불러오기 상태, 표(children), 쪽 이동 */
export function LabCatalogSection({ catalog, label, heading, filterLabel, placeholder, filters, loadingText, emptyText,
  pagerLabel, children }) {
  const { list, paging, total, records } = catalog;
  return <section className="block" aria-label={label}>
    <div className="block-head">
      <h2>{heading}</h2>
      {list.data && <span className="small faint">{total.toLocaleString("ko")}개</span>}
    </div>
    <CatalogFilters label={filterLabel} placeholder={placeholder} paging={paging} filters={catalog.filters} onFilter={catalog.filter}>
      {filters}
    </CatalogFilters>
    <LoadState loading={list.loading && !list.data} error={list.error} retry={list.reload}>{loadingText}</LoadState>
    {list.data && !records.length && !list.loading && !list.error && <Empty>{emptyText}</Empty>}
    {records.length > 0 && children}
    <CatalogPager offset={paging.offset} size={paging.size} total={total} busy={list.loading}
      onPage={paging.setOffset} label={pagerLabel} />
  </section>;
}

/** 계정별 버전 별칭 편집. 빈 값으로 저장하면 이름표를 지운다. */
function VersionAlias({ record, catalog }) {
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(record.alias || "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api(`${catalog.path}/alias`, { method: "PUT", body: {
        kind: record.kind, record_id: record.record_id, filename: record.filename, alias: value,
      } });
      setEditing(false);
      catalog.list.reload();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }
  return <td className="version-alias" onClick={(event) => event.stopPropagation()}>
    {editing ? <form onSubmit={save} className="form-stack">
      <label htmlFor={id} className="small">별칭</label>
      <input id={id} autoFocus maxLength={120} value={value} placeholder="비우면 별칭 삭제"
        onChange={(event) => setValue(event.target.value)} />
      <div className="actions">
        <Button className="btn btn-sm" type="submit" busy={busy}>저장</Button>
        <Button className="btn btn-sm btn-quiet" disabled={busy} onClick={() => setEditing(false)}>취소</Button>
      </div>
      {error && <p className="error small" role="alert">{error}</p>}
    </form> : <button className="alias-edit" type="button" aria-label={record.alias ? `별칭 편집: ${record.alias}` : "별칭 지정"}
      onClick={() => { setValue(record.alias || ""); setError(""); setEditing(true); }}>
      {record.alias || <span className="faint">별칭 지정</span>}
    </button>}
  </td>;
}

/** 별칭 다음 칸들은 row(record, 열기 버튼)으로 그린다. 완료된 줄은 버튼·링크 외의 영역에서도 열린다. */
export function CatalogTable({ className, label, columns, records, rowKey, onOpen, name, row, catalog }) {
  return <div className="table-wrap">
    <table className={`data-table version-catalog-table ${className}`} aria-label={label}>
      <thead><tr><th scope="col">별칭</th>{columns.map((column) => <th key={column} scope="col">{column}</th>)}</tr></thead>
      <tbody>{records.map((record) => {
        const ready = record.status === "done";
        return <tr key={rowKey(record)} className={ready ? "version-catalog-ready" : undefined}
          onClick={ready ? (event) => { if (!event.target.closest("button, a")) onOpen(record); } : undefined}>
          <VersionAlias record={record} catalog={catalog} />
          {row(record, ready ? <button type="button" className="link-btn" onClick={() => onOpen(record)}>{name(record)}</button>
            : name(record))}
        </tr>;
      })}</tbody>
    </table>
  </div>;
}
