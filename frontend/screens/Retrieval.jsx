import { useState } from "react";
import { Button, Empty, LoadState, StatusTag } from "../components/ui.jsx";
import { fmtTime } from "../lib/format.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";
import { BuildIndexDialog } from "./BuildIndexDialog.jsx";
import {
  CatalogFilter, CatalogFilters, CatalogPager, useCatalogList, useCatalogPaging, VERSION_STATUS, VersionProgress,
} from "./labs/VersionCatalog.jsx";
import { SearchResultDialog } from "./retrieval/SearchResultDialog.jsx";
import { SEARCH_SOURCES, SearchSetupDialog } from "./retrieval/SearchSetupDialog.jsx";

const FILTERS = { method: "", status: "", source_stage: "", from: "", to: "" };
const RESULT_KINDS = new Set(["preview", "work", "archive", "version"]);
const STAGES = { chunking: "청킹", embedding: "임베딩", index: "공유 인덱스" };
const COLUMNS = ["질문", "입력 버전", "검색 방식", "생성 시각", "상태", "결과 수", "버전", "진행 상황"];
const SOURCE_OPTIONS = Object.entries(STAGES).map(([name, label]) => ({ name, label }));

function SearchSource({ source }) {
  if (!source) return "—";
  const label = STAGES[source.stage] || source.stage;
  if (Object.hasOwn(SEARCH_SOURCES, source.stage)) {
    return <a aria-label={`${label} 버전 ${source.record_id}`}
      href={href(source.stage, { kind: source.kind, version: source.record_id })}>
      <span>{label}</span> <code>{source.record_id}</code>
    </a>;
  }
  return <><span>{label}</span> <code>{source.record_id}</code></>;
}

function SearchTable({ records, onOpen, onRetry }) {
  return <div className="table-wrap">
    <table className="data-table version-catalog-table retrieval-version-table" aria-label="검색 기록 목록">
      <thead><tr>{COLUMNS.map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{records.map((record) => {
        const ready = record.status === "done";
        const question = record.question || "—";
        return <tr key={`${record.kind}-${record.record_id}`} className={ready ? "version-catalog-ready" : undefined}
          onClick={ready ? (event) => { if (!event.target.closest("button, a")) onOpen(record); } : undefined}>
          <td>{ready ? <button type="button" className="link-btn" onClick={() => onOpen(record)}>
            <span className="retrieval-version-question">{question}</span>
          </button> : <span className="retrieval-version-question">{question}</span>}</td>
          <td><SearchSource source={record.source} /></td>
          <td>{record.method_label || record.method || "—"}</td>
          <td>{record.created_at ? fmtTime(record.created_at) : "—"}</td>
          <td><StatusTag status={record.status} label={VERSION_STATUS[record.status]} /></td>
          <td className="num">{record.hit_count?.toLocaleString("ko") ?? "—"}</td>
          <td><code>{record.version || record.record_id}</code></td>
          <td><VersionProgress record={record} label="검색 진행 상황" retryLabel="다시 검색"
            onRetry={Object.hasOwn(SEARCH_SOURCES, record.source?.stage) ? onRetry : undefined} /></td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

export function Retrieval({ active }) {
  const { params } = useRoute();
  const [filters, setFilters] = useState(FILTERS);
  const [creating, setCreating] = useState(null);
  const [building, setBuilding] = useState(false);
  const paging = useCatalogPaging(12);
  const { offset, size } = paging;
  const list = useCatalogList("/data/versions/search", paging, filters, active);

  function filter(name, value) {
    setFilters((prior) => ({ ...prior, [name]: value }));
    paging.setOffset(0);
  }

  function openResult(record) {
    setCreating(null);
    setRouteParams({ version: record.record_id, kind: record.kind });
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
  const selected = id && RESULT_KINDS.has(kind)
    ? records.find((record) => record.kind === kind && record.record_id === id) || { kind, record_id: id }
    : null;

  return <section id="view-retrieval" className="view-section">
    <header className="page-head">
      <h1 tabIndex={-1}>검색</h1>
      <div className="actions">
        <Button aria-haspopup="dialog" onClick={() => setBuilding(true)}>인덱스 빌드…</Button>
        <Button className="btn btn-primary" aria-haspopup="dialog" onClick={() => setCreating({})}>새 검색</Button>
      </div>
    </header>
    <section className="block" aria-label="저장된 검색 기록">
      <div className="block-head">
        <h2>검색 기록</h2>
        {list.data && <span className="small faint">{total.toLocaleString("ko")}개</span>}
      </div>
      <CatalogFilters label="검색 기록 필터" placeholder="질문, 입력 버전 또는 검색 버전"
        paging={paging} filters={filters} onFilter={filter}>
        <CatalogFilter label="검색 방식" options={list.data?.methods || []} value={filters.method}
          onChange={(value) => filter("method", value)} />
        <CatalogFilter label="입력 유형" options={SOURCE_OPTIONS} value={filters.source_stage}
          onChange={(value) => filter("source_stage", value)} />
      </CatalogFilters>
      <LoadState loading={list.loading && !list.data} error={list.error} retry={list.reload}>검색 기록을 불러오는 중입니다.</LoadState>
      {list.data && !records.length && !list.loading && !list.error && <Empty>표시할 검색 기록이 없습니다.</Empty>}
      {records.length > 0 && <SearchTable records={records} onOpen={openResult} onRetry={setCreating} />}
      <CatalogPager offset={offset} size={size} total={total} busy={list.loading} onPage={paging.setOffset}
        label="검색 기록 목록 페이지" />
    </section>
    {active && building && <BuildIndexDialog onClose={() => setBuilding(false)} />}
    {active && creating && <SearchSetupDialog initial={creating} onClose={() => setCreating(null)}
      onQueued={queued} onOpenResult={openResult} />}
    {active && !creating && !building && selected && <SearchResultDialog key={`${kind}-${id}`}
      record={selected} onClose={() => setRouteParams({ version: null, kind: null })} />}
  </section>;
}
