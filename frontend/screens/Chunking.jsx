import { useState } from "react";
import { Button, Empty, LoadState, StatusTag } from "../components/ui.jsx";
import { fmtTime } from "../lib/format.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";
import { ChunkSetupDialog } from "./chunking/ChunkSetupDialog.jsx";
import { ChunkResultDialog } from "./chunking/ChunkResultDialog.jsx";
import { CatalogFilter, CatalogFilters, CatalogPager, useCatalogList, useCatalogPaging, VERSION_STATUS, VersionProgress } from "./labs/VersionCatalog.jsx";

const FILTERS = { parser: "", method: "", status: "", from: "", to: "" };
const RESULT_KINDS = new Set(["version", "work", "index", "preview"]);
const COLUMNS = ["문서명", "파싱 버전", "파서", "분할 방식", "생성 시각", "상태", "청크 수", "버전", "진행 상황"];

function ChunkTable({ records, onOpen, onRetry }) {
  return <div className="table-wrap">
    <table className="data-table version-catalog-table chunk-version-table" aria-label="청킹 버전 목록">
      <thead><tr>{COLUMNS.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{records.map((record) => {
        const ready = record.status === "done";
        const filename = record.filename || "—";
        const sourceLink = record.source && href("pdf", { kind: record.source.kind, version: record.source.record_id });
        return <tr key={`${record.kind}-${record.record_id}`} className={ready ? "version-catalog-ready" : undefined}
          onClick={ready ? (event) => { if (!event.target.closest("button, a")) onOpen(record); } : undefined}>
          <td>{ready ? <button className="link-btn" type="button" onClick={() => onOpen(record)}>{filename}</button> : filename}</td>
          <td>{sourceLink ? <a href={sourceLink}><code>{record.parse_version || record.source.record_id}</code></a>
            : <code>{record.parse_version || "—"}</code>}</td>
          <td>{record.parser_label || record.parser || "—"}</td>
          <td>{record.method_label || record.method || "—"}</td>
          <td>{record.created_at ? fmtTime(record.created_at) : "—"}</td>
          <td><StatusTag status={record.status} label={VERSION_STATUS[record.status]} /></td>
          <td className="num">{record.chunk_count ?? "—"}</td>
          <td><code>{record.version || record.record_id}</code></td>
          <td><VersionProgress record={record} label={`${filename} 청킹 진행`} retryLabel="다시 청킹"
            onRetry={record.source && record.chunking ? onRetry : undefined} /></td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

export function Chunking({ active }) {
  const { params } = useRoute();
  const [filters, setFilters] = useState(FILTERS);
  const paging = useCatalogPaging(12);
  const [creating, setCreating] = useState(null);
  const list = useCatalogList("/data/versions/chunking", paging, filters, active);

  function filter(name, value) {
    setFilters((old) => ({ ...old, [name]: value }));
    paging.setOffset(0);
  }

  function openVersion(record) {
    setCreating(null);
    setRouteParams({ version: record.record_id, kind: record.kind, doc: null });
  }

  function queued() {
    setCreating(null);
    setFilters(FILTERS);
    paging.reset();
    list.reload();
  }

  const records = list.data?.records || [];
  const total = list.data?.total || 0;
  const id = params.get("version");
  const kind = params.get("kind") || "preview";
  const selected = id && RESULT_KINDS.has(kind) ? records.find((record) => record.kind === kind && record.record_id === id)
    || { kind, record_id: id } : null;

  return <section id="view-chunking" className="view-section">
    <header className="page-head">
      <h1 tabIndex={-1}>청킹</h1>
      <Button className="btn btn-primary" aria-haspopup="dialog" onClick={() => setCreating({})}>새 청킹</Button>
    </header>
    <section className="block" aria-label="청킹 버전">
      <div className="block-head">
        <h2>청킹 버전</h2>
        {list.data && <span className="small faint">{total.toLocaleString("ko")}개</span>}
      </div>
      <CatalogFilters label="청킹 버전 필터" placeholder="문서명, 파싱 버전 또는 청킹 버전" paging={paging} filters={filters} onFilter={filter}>
        <CatalogFilter label="파서" value={filters.parser} options={list.data?.parsers || []} onChange={(value) => filter("parser", value)} />
        <CatalogFilter label="분할 방식" value={filters.method} options={list.data?.methods || []}
          onChange={(value) => filter("method", value)} />
      </CatalogFilters>
      <LoadState loading={list.loading && !list.data} error={list.error} retry={list.reload}>청킹 버전을 불러오는 중입니다.</LoadState>
      {list.data && !records.length && !list.loading && !list.error && <Empty>표시할 청킹 버전이 없습니다.</Empty>}
      {records.length > 0 && <ChunkTable records={records} onOpen={openVersion} onRetry={setCreating} />}
      <CatalogPager offset={paging.offset} size={paging.size} total={total} busy={list.loading}
        onPage={paging.setOffset} label="청킹 버전 목록 페이지" />
    </section>
    {active && creating && <ChunkSetupDialog initial={creating} onClose={() => setCreating(null)} onQueued={queued} onOpenVersion={openVersion} />}
    {active && !creating && selected && <ChunkResultDialog key={`${kind}-${id}`} selection={selected} filename={params.get("doc")}
      onDocument={(doc) => setRouteParams({ doc })} onClose={() => setRouteParams({ version: null, kind: null, doc: null })} />}
  </section>;
}
