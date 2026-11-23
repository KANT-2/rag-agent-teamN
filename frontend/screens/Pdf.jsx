import { useState } from "react";
import { Button, Empty, LoadState, StatusTag } from "../components/ui.jsx";
import { fmtTime } from "../lib/format.js";
import { setRouteParams, useRoute } from "../lib/router.js";
import { CatalogFilter, CatalogFilters, CatalogPager, useCatalogList, useCatalogPaging, VERSION_STATUS, VersionProgress } from "./labs/VersionCatalog.jsx";
import { PdfParseDialog } from "./pdf/PdfParseDialog.jsx";
import { PdfVersionDialog, RawPdfDialog } from "./pdf/PdfResultDialogs.jsx";

const FILTERS = { parser: "", status: "", from: "", to: "" };
const VERSION_KINDS = new Set(["version", "work", "archive", "preview"]);

function VersionTable({ records, onOpen, onRetry }) {
  return <div className="table-wrap">
    <table className="data-table version-catalog-table pdf-version-table" aria-label="PDF 파싱 버전 목록">
      <thead><tr>
        {["문서명", "파서", "생성 시각", "상태", "쪽 수", "버전", "진행 상황"].map((label) =>
          <th key={label} scope="col">{label}</th>)}
      </tr></thead>
      <tbody>{records.map((record) => {
        const ready = record.status === "done";
        return <tr key={`${record.kind}-${record.record_id}-${record.filename}`} className={ready ? "version-catalog-ready" : undefined}
          onClick={ready ? (event) => { if (!event.target.closest("button")) onOpen(record); } : undefined}>
          <td>{ready ? <button className="link-btn" type="button" onClick={() => onOpen(record)}>
            {record.filename}</button> : record.filename}</td>
          <td>{record.parser_label || "—"}</td>
          <td>{record.created_at ? fmtTime(record.created_at) : "—"}</td>
          <td><StatusTag status={record.status} label={VERSION_STATUS[record.status]} /></td>
          <td className="num">{record.page_count ?? "—"}</td>
          <td><code>{record.version}</code></td>
          <td><VersionProgress record={record} label={`${record.filename} 파싱 진행`} pageCount={record.page_count}
            onRetry={onRetry} retryLabel="다시 파싱" /></td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

export function Pdf({ active }) {
  const { params } = useRoute();
  const [filters, setFilters] = useState(FILTERS);
  const paging = useCatalogPaging(12);
  const [creating, setCreating] = useState(null);
  const recordId = params.get("version");
  const kind = params.get("kind") || "preview";
  const linkedDocument = params.get("doc");
  const initialPage = Number(params.get("page")) || 1;

  const list = useCatalogList("/data/versions/pdf", paging, filters, active);

  function filter(name, value) {
    setFilters((old) => ({ ...old, [name]: value }));
    paging.setOffset(0);
  }

  function openVersion(record) {
    setCreating(null);
    setRouteParams({ version: record.record_id, kind: record.kind, doc: record.kind === "work" ? record.filename : null, page: null });
  }

  function closeResult() {
    setRouteParams({ version: null, kind: null, doc: null, page: null });
  }

  function goToPage(page) {
    setRouteParams({ page });
  }

  function queued() {
    setCreating(null);
    paging.reset();
    setFilters(FILTERS);
    list.reload();
  }

  const records = list.data?.records || [];
  const matched = records.find((record) => record.record_id === recordId && record.kind === kind
    && (!linkedDocument || record.filename === linkedDocument));
  const selected = recordId && VERSION_KINDS.has(kind)
    ? { ...matched, record_id: recordId, kind, page: initialPage, filename: linkedDocument || matched?.filename }
    : null;
  const total = list.data?.total || 0;

  return <section id="view-pdf" className="view-section">
    <header className="page-head">
      <h1 tabIndex={-1}>PDF 분석</h1>
      <Button className="btn btn-primary" aria-haspopup="dialog" onClick={() => setCreating({})}>새 파싱</Button>
    </header>
    <section className="block" aria-label="PDF 파싱 버전">
      <div className="block-head">
        <h2>파싱 버전</h2>
        {list.data && <span className="small faint">{total.toLocaleString("ko")}개</span>}
      </div>
      <CatalogFilters label="파싱 버전 필터" placeholder="문서명, 파서 또는 버전" paging={paging} filters={filters} onFilter={filter}>
        <CatalogFilter label="파서" value={filters.parser} options={list.data?.parsers || []} onChange={(value) => filter("parser", value)} />
      </CatalogFilters>
      <LoadState loading={list.loading && !list.data} error={list.error} retry={list.reload}>
        파싱 버전을 불러오는 중입니다.
      </LoadState>
      {list.data && records.length === 0 && !list.loading && !list.error && <Empty>표시할 파싱 버전이 없습니다.</Empty>}
      {records.length > 0 && <VersionTable records={records} onOpen={openVersion}
        onRetry={(record) => setCreating({ filename: record.filename, parse: record.parse })} />}
      <CatalogPager offset={paging.offset} size={paging.size} total={total} busy={list.loading}
        onPage={paging.setOffset} label="파싱 버전 목록 페이지" />
    </section>
    {active && creating && <PdfParseDialog initial={creating} onClose={() => setCreating(null)}
      onQueued={queued} onOpenVersion={openVersion} />}
    {active && !creating && selected && <PdfVersionDialog key={`${kind}-${recordId}`} selection={selected}
      onPage={goToPage} onClose={closeResult} />}
    {active && !creating && !selected && linkedDocument && <RawPdfDialog key={linkedDocument} filename={linkedDocument}
      position={initialPage} onPage={goToPage} onClose={closeResult} />}
  </section>;
}
