import { FlowStrip } from '../components/FlowStrip.jsx';
import { DataNav } from '../components/DataNav.jsx';
import { StageIntro } from "../components/Glossary.jsx";
import { glossary } from "../lib/glossary.js";
import { Button, ScreenTitle, StatusTag } from "../components/ui.jsx";
import { fmtTime } from "../lib/format.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";
import { ChunkSetupDialog } from "./chunking/ChunkSetupDialog.jsx";
import { ChunkResultDialog } from "./chunking/ChunkResultDialog.jsx";
import { CatalogFilter, VERSION_STATUS, VersionProgress } from "./labs/VersionCatalog.jsx";
import { CatalogTable, LabCatalogSection, routeVersion, useLabCatalog } from "./labs/LabCatalog.jsx";

const FILTERS = { parser: "", method: "", status: "", from: "", to: "" };
const RESULT_KINDS = new Set(["version", "work", "index"]);
const COLUMNS = ["문서명", "파싱 버전", "파서", "분할 방식", "생성 시각", "상태", "청크 수", "버전", "진행 상황"];

export function Chunking({ active }) {
  const { params } = useRoute();
  const catalog = useLabCatalog("/data/versions/chunking", FILTERS, active);
  const { creating, setCreating, records, filters, filter } = catalog;
  const openVersion = (record) => catalog.open({ version: record.record_id, kind: record.kind, doc: null });
  const route = routeVersion(params, RESULT_KINDS, "version");
  const selected = route
    ? records.find((record) => record.kind === route.kind && record.record_id === route.id) || { kind: route.kind, record_id: route.id }
    : null;

  return <section id="view-chunking" className="view-section">
    <header className="page-head">
      <div><ScreenTitle>{glossary("chunking").plain}<small>{glossary("chunking").term}</small></ScreenTitle><p>{glossary("chunking").what}</p></div>
      <a className="btn btn-primary" href="/rag-work">새 작업 시작하기</a><Button className="btn btn-quiet" aria-haspopup="dialog" onClick={() => setCreating({})}>고급: 이 단계만 따로 만들기<span className="sr-only"> · 조각 나누기</span></Button>
    </header>
    <DataNav current="chunking" />
    <FlowStrip stage="chunking" record={records.find(record=>record.record_id===params.get("version")) || records[0]}/>
    <StageIntro name="chunking" />
    <LabCatalogSection catalog={catalog} label="청킹 버전" heading={`${glossary('chunking').plain} 결과`} filterLabel="청킹 버전 필터"
      placeholder="별칭, 문서명, 파싱 버전 또는 청킹 버전" loadingText="청킹 버전을 불러오는 중이에요."
      emptyText="표시할 청킹 버전이 없어요." pagerLabel="청킹 버전 목록 페이지"
      filters={<>
        <CatalogFilter label="파서" value={filters.parser} options={catalog.list.data?.parsers || []} onChange={(value) => filter("parser", value)} />
        <CatalogFilter label="분할 방식" value={filters.method} options={catalog.list.data?.methods || []}
          onChange={(value) => filter("method", value)} />
      </>}>
      <CatalogTable onRetry={setCreating} className="chunk-version-table" label="청킹 버전 목록" columns={COLUMNS} records={records}
        rowKey={(record) => `${record.kind}-${record.record_id}`} onOpen={openVersion}
        name={(record) => record.filename || "—"} row={(record, name) => {
          const sourceLink = record.source && href("pdf", { kind: record.source.kind, version: record.source.record_id });
          return <>
            <td>{name}</td>
            <td>{sourceLink ? <a href={sourceLink}><code>{record.parse_version || record.source.record_id}</code></a>
              : <code>{record.parse_version || "—"}</code>}</td>
            <td>{record.parser_label || record.parser || "—"}</td>
            <td>{record.method_label || record.method || "—"}</td>
            <td>{record.created_at ? fmtTime(record.created_at) : "—"}</td>
            <td><StatusTag status={record.status} label={VERSION_STATUS[record.status]} /></td>
            <td className="num">{record.chunk_count ?? "—"}</td>
            <td><code>{record.version || record.record_id}</code></td>
            <td><VersionProgress syncKind="chunking" record={record} label={`${record.filename || "—"} 청킹 진행`} retryLabel="조각 다시 나누기"
              onRetry={record.source && record.chunking ? setCreating : undefined} /></td>
          </>;
        }} />
    </LabCatalogSection>
    {active && creating && <ChunkSetupDialog initial={creating} onClose={() => setCreating(null)} onQueued={catalog.queued}
      onOpenVersion={openVersion} />}
    {active && !creating && selected && <ChunkResultDialog key={`${route.kind}-${route.id}`} selection={selected}
      filename={params.get("doc")} onDocument={(doc) => setRouteParams({ doc })}
      onClose={() => setRouteParams({ version: null, kind: null, doc: null })} />}
  </section>;
}
