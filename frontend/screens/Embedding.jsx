import { useState } from "react";
import { Button, Empty, LoadState, StatusTag } from "../components/ui.jsx";
import { fmtTime } from "../lib/format.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";
import { CatalogFilter, CatalogFilters, CatalogPager, useCatalogList, useCatalogPaging, VERSION_STATUS, VersionProgress } from "./labs/VersionCatalog.jsx";
import { EmbeddingConfigDialog } from "./embedding/EmbeddingConfigDialog.jsx";
import { EmbeddingResultDialog } from "./embedding/EmbeddingResultDialog.jsx";

const FILTERS = { model: "", status: "", from: "", to: "" };
const KINDS = new Set(["version", "work", "index", "preview"]);

function SourceLinks({ sources = [] }) {
  if (!sources.length) return "—";
  return sources.map((source) => <a key={`${source.kind}-${source.record_id}`}
    href={href("chunking", { kind: source.kind, version: source.record_id })}
    aria-label={`청킹 버전 ${source.record_id}`}><code>{source.record_id}</code></a>);
}

function VersionTable({ records, onOpen, onRetry }) {
  return <div className="table-wrap">
    <table className="data-table version-catalog-table embedding-version-table" aria-label="임베딩 버전 목록">
      <thead><tr>
        {["문서명", "청킹 버전", "모델", "차원", "벡터 수", "생성 시각", "상태", "버전", "진행 상황"].map((label) =>
          <th key={label} scope="col">{label}</th>)}
      </tr></thead>
      <tbody>{records.map((record) => {
        const ready = record.status === "done";
        const name = record.filename || record.label || "—";
        return <tr key={`${record.kind}-${record.record_id}`} className={ready ? "version-catalog-ready" : undefined}
          onClick={ready ? (event) => { if (!event.target.closest("button, a")) onOpen(record); } : undefined}>
          <td>{ready ? <button type="button" className="link-btn" onClick={() => onOpen(record)}>
            {name}
          </button> : name}
            {record.kind === "preview" && record.filename !== "텍스트 비교" && <div className="small faint">텍스트 비교</div>}
          </td>
          <td><div className="embedding-version-sources"><SourceLinks sources={record.sources} /></div></td>
          <td>{record.model || "—"}</td>
          <td className="num">{record.dimension?.toLocaleString("ko") ?? "—"}</td>
          <td className="num">{record.vector_count?.toLocaleString("ko") ?? "—"}</td>
          <td>{record.created_at ? fmtTime(record.created_at) : "—"}</td>
          <td><StatusTag status={record.status} label={VERSION_STATUS[record.status]} /></td>
          <td><code>{record.version}</code></td>
          <td><VersionProgress record={record} label={`${name} 임베딩 진행`} onRetry={onRetry} retryLabel="다시 임베딩" /></td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

export function Embedding({ active }) {
  const { params } = useRoute();
  const [filters, setFilters] = useState(FILTERS);
  const paging = useCatalogPaging(12);
  const [creating, setCreating] = useState(null);
  const id = params.get("version");
  const kind = params.get("kind") || "version";

  const list = useCatalogList("/data/versions/embedding", paging, filters, active);

  function filter(name, value) {
    setFilters((old) => ({ ...old, [name]: value }));
    paging.setOffset(0);
  }

  function openVersion(record) {
    setCreating(null);
    setRouteParams({ version: record.record_id, kind: record.kind });
  }

  function queued() {
    setCreating(null);
    paging.reset();
    setFilters(FILTERS);
    list.reload();
  }

  const records = list.data?.records || [];
  const total = list.data?.total || 0;

  return <section id="view-embedding" className="view-section">
    <header className="page-head">
      <h1 tabIndex={-1}>임베딩</h1>
      <Button className="btn btn-primary" aria-haspopup="dialog" onClick={() => setCreating({})}>새 임베딩</Button>
    </header>
    <section className="block" aria-label="저장된 임베딩 버전">
      <div className="block-head">
        <h2>임베딩 버전</h2>
        {list.data && <span className="small faint">{total.toLocaleString("ko")}개</span>}
      </div>
      <CatalogFilters label="임베딩 버전 필터" placeholder="문서명, 청킹 버전, 모델 또는 버전"
        paging={paging} filters={filters} onFilter={filter}>
        <CatalogFilter label="모델" value={filters.model} options={(list.data?.models || []).map((name) => ({ name, label: name }))}
          onChange={(value) => filter("model", value)} />
      </CatalogFilters>
      <LoadState loading={list.loading && !list.data} error={list.error} retry={list.reload}>
        임베딩 버전을 불러오는 중입니다.
      </LoadState>
      {list.data && records.length === 0 && !list.loading && !list.error && <Empty>표시할 임베딩 버전이 없습니다.</Empty>}
      {records.length > 0 && <VersionTable records={records} onOpen={openVersion} onRetry={setCreating} />}
      <CatalogPager offset={paging.offset} size={paging.size} total={total} busy={list.loading}
        onPage={paging.setOffset} label="임베딩 버전 목록 페이지" />
    </section>
    {active && creating && <EmbeddingConfigDialog initial={creating} onClose={() => setCreating(null)}
      onQueued={queued} onOpenVersion={openVersion} />}
    {active && !creating && id && KINDS.has(kind) && <EmbeddingResultDialog key={`${kind}-${id}`}
      recordId={id} kind={kind} onClose={() => setRouteParams({ version: null, kind: null })} />}
  </section>;
}
