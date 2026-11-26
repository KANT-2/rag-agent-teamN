import { FlowStrip } from '../components/FlowStrip.jsx';
import { DataNav } from '../components/DataNav.jsx';
import { StageIntro } from "../components/Glossary.jsx";
import { glossary } from "../lib/glossary.js";
import { Button, ScreenTitle, StatusTag } from "../components/ui.jsx";
import { fmtTime } from "../lib/format.js";
import { setRouteParams, useRoute } from "../lib/router.js";
import { CatalogFilter, VERSION_STATUS, VersionProgress } from "./labs/VersionCatalog.jsx";
import { CatalogTable, LabCatalogSection, routeVersion, useLabCatalog } from "./labs/LabCatalog.jsx";
import { PdfParseDialog } from "./pdf/PdfParseDialog.jsx";
import { PdfVersionDialog, RawPdfDialog } from "./pdf/PdfResultDialogs.jsx";

const FILTERS = { parser: "", status: "", from: "", to: "" };
const VERSION_KINDS = new Set(["version", "work", "archive"]);
const COLUMNS = ["문서명", "파서", "생성 시각", "상태", "쪽 수", "버전", "진행 상황"];

export function Pdf({ active }) {
  const { params } = useRoute();
  const catalog = useLabCatalog("/data/versions/pdf", FILTERS, active);
  const { creating, setCreating, records } = catalog;
  const route = routeVersion(params, VERSION_KINDS, "version");
  const linkedDocument = params.get("doc");
  const initialPage = Number(params.get("page")) || 1;

  const openVersion = (record) => catalog.open({ version: record.record_id, kind: record.kind,
    doc: record.kind === "work" ? record.filename : null, page: null });
  const closeResult = () => setRouteParams({ version: null, kind: null, doc: null, page: null });
  const goToPage = (page) => setRouteParams({ page });

  const matched = route && records.find((record) => record.record_id === route.id && record.kind === route.kind
    && (!linkedDocument || record.filename === linkedDocument));
  const selected = route
    ? { ...matched, record_id: route.id, kind: route.kind, page: initialPage, filename: linkedDocument || matched?.filename }
    : null;

  return <section id="view-pdf" className="view-section">
    <header className="page-head">
      <div><ScreenTitle>{glossary("parse").plain}<small>{glossary("parse").term}</small></ScreenTitle><p>{glossary("parse").what}</p></div>
      <a className="btn btn-primary" href="/rag-work">새 작업 시작하기</a><Button className="btn btn-quiet" aria-haspopup="dialog" onClick={() => setCreating({})}>고급: 이 단계만 따로 만들기<span className="sr-only"> · 문서 읽기</span></Button>
    </header>
    <DataNav current="pdf" />
    <FlowStrip stage="pdf" record={records.find(record=>record.record_id===params.get("version")) || records[0]}/>
    <StageIntro name="parse" />
    <LabCatalogSection catalog={catalog} label="PDF 파싱 버전" heading={`${glossary('parse').plain} 결과`} filterLabel="파싱 버전 필터"
      placeholder="별칭, 문서명, 파서 또는 버전" loadingText="파싱 버전을 불러오는 중이에요." emptyText="표시할 파싱 버전이 없어요."
      pagerLabel="파싱 버전 목록 페이지"
      filters={<CatalogFilter label="파서" value={catalog.filters.parser} options={catalog.list.data?.parsers || []}
        onChange={(value) => catalog.filter("parser", value)} />}>
      <CatalogTable onRetry={setCreating} className="pdf-version-table" label="PDF 파싱 버전 목록" columns={COLUMNS} records={records}
        rowKey={(record) => `${record.kind}-${record.record_id}-${record.filename}`} onOpen={openVersion}
        name={(record) => record.filename} row={(record, name) => <>
          <td>{name}</td>
          <td>{record.parser_label || "—"}</td>
          <td>{record.created_at ? fmtTime(record.created_at) : "—"}</td>
          <td><StatusTag status={record.status} label={VERSION_STATUS[record.status]} /></td>
          <td className="num">{record.page_count ?? "—"}</td>
          <td><code>{record.version}</code></td>
          <td><VersionProgress syncKind="parsing" record={record} label={`${record.filename} 파싱 진행`} pageCount={record.page_count}
            onRetry={(retry) => setCreating({ filename: retry.filename, parse: retry.parse })} retryLabel="문서 다시 읽기" /></td>
        </>} />
    </LabCatalogSection>
    {active && creating && <PdfParseDialog initial={creating} onClose={() => setCreating(null)}
      onQueued={catalog.queued} onOpenVersion={openVersion} />}
    {active && !creating && selected && <PdfVersionDialog key={`${route.kind}-${route.id}`} selection={selected}
      onPage={goToPage} onClose={closeResult} />}
    {active && !creating && !selected && linkedDocument && <RawPdfDialog key={linkedDocument} filename={linkedDocument}
      position={initialPage} onPage={goToPage} onClose={closeResult} />}
  </section>;
}
