import { FlowStrip } from '../components/FlowStrip.jsx';
import { DataNav } from '../components/DataNav.jsx';
import { StageIntro } from "../components/Glossary.jsx";
import { glossary } from "../lib/glossary.js";
import { useState } from "react";
import { Button, ScreenTitle, StatusTag } from "../components/ui.jsx";
import { fmtTime } from "../lib/format.js";
import { LAB_STAGE_LABELS } from "../lib/labels.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";
import { BuildIndexDialog } from "./BuildIndexDialog.jsx";
import { CatalogFilter, VERSION_STATUS, VersionProgress } from "./labs/VersionCatalog.jsx";
import { CatalogTable, LabCatalogSection, routeVersion, useLabCatalog } from "./labs/LabCatalog.jsx";
import { SearchResultDialog } from "./retrieval/SearchResultDialog.jsx";
import { SEARCH_SOURCES, SearchSetupDialog } from "./retrieval/SearchSetupDialog.jsx";

const FILTERS = { method: "", status: "", source_stage: "", from: "", to: "" };
const RESULT_KINDS = new Set(["preview", "work", "archive", "version"]);
const COLUMNS = ["질문", "입력 버전", "검색 방식", "생성 시각", "상태", "결과 수", "버전", "진행 상황"];
const SOURCE_OPTIONS = ["chunking", "embedding", "index"].map((name) => ({ name, label: LAB_STAGE_LABELS[name] }));

function SearchSource({ source }) {
  if (!source) return "—";
  const label = LAB_STAGE_LABELS[source.stage] || source.stage;
  if (Object.hasOwn(SEARCH_SOURCES, source.stage)) {
    return <a aria-label={`${label} 버전 ${source.record_id}`}
      href={href(source.stage, { kind: source.kind, version: source.record_id })}>
      <span>{label}</span> <code>{source.record_id}</code>
    </a>;
  }
  return <><span>{label}</span> <code>{source.record_id}</code></>;
}

export function Retrieval({ active }) {
  const { params } = useRoute();
  const catalog = useLabCatalog("/data/versions/search", FILTERS, active);
  const { creating, setCreating, records, filters, filter } = catalog;
  const [building, setBuilding] = useState(false);
  const openResult = (record) => catalog.open({ version: record.record_id, kind: record.kind });
  const route = routeVersion(params, RESULT_KINDS, "preview");
  const selected = route
    ? records.find((record) => record.kind === route.kind && record.record_id === route.id) || { kind: route.kind, record_id: route.id }
    : null;

  return <section id="view-retrieval" className="view-section">
    <header className="page-head">
      <div><ScreenTitle>{glossary("retrieval").plain}<small>{glossary("retrieval").term}</small></ScreenTitle><p>{glossary("retrieval").what}</p></div>
      <div className="actions">
        <details className="page-tools"><summary>색인 만들기 도구</summary><div><Button aria-haspopup="dialog" onClick={() => setBuilding(true)}>원본 PDF로 공유 인덱스 만들기…</Button></div></details>
        <a className="btn btn-primary" href="/rag-work">새 작업 시작하기</a><Button className="btn btn-quiet" aria-haspopup="dialog" onClick={() => setCreating({})}>고급: 이 단계만 따로 만들기<span className="sr-only"> · 찾아보기</span></Button>
      </div>
    </header>
    <DataNav current="retrieval" />
    <FlowStrip stage="retrieval" record={records.find(record=>record.record_id===params.get("version")) || records[0]}/>
    <StageIntro name="retrieval" />
    <LabCatalogSection catalog={catalog} label="저장된 검색 기록" heading="검색 기록" filterLabel="검색 기록 필터"
      placeholder="별칭, 질문, 입력 버전 또는 검색 버전" loadingText="검색 기록을 불러오는 중이에요."
      emptyText="표시할 검색 기록이 없어요." pagerLabel="검색 기록 목록 페이지"
      filters={<>
        <CatalogFilter label="검색 방식" options={catalog.list.data?.methods || []} value={filters.method}
          onChange={(value) => filter("method", value)} />
        <CatalogFilter label="입력 유형" options={SOURCE_OPTIONS} value={filters.source_stage}
          onChange={(value) => filter("source_stage", value)} />
      </>}>
      <CatalogTable onRetry={setCreating} className="retrieval-version-table" label="검색 기록 목록" columns={COLUMNS} records={records}
        rowKey={(record) => `${record.kind}-${record.record_id}`} onOpen={openResult}
        name={(record) => <span className="retrieval-version-question">{record.question || "—"}</span>}
        row={(record, question) => <>
          <td>{question}</td>
          <td><SearchSource source={record.source} /></td>
          <td>{record.method_label || record.method || "—"}</td>
          <td>{record.created_at ? fmtTime(record.created_at) : "—"}</td>
          <td><StatusTag status={record.status} label={VERSION_STATUS[record.status]} /></td>
          <td className="num">{record.hit_count?.toLocaleString("ko") ?? "—"}</td>
          <td><code>{record.version || record.record_id}</code></td>
          <td><VersionProgress record={record} label="검색 진행 상황" retryLabel="다시 찾아보기"
            onRetry={Object.hasOwn(SEARCH_SOURCES, record.source?.stage) ? setCreating : undefined} /></td>
        </>} />
    </LabCatalogSection>
    {active && building && <BuildIndexDialog onClose={() => setBuilding(false)} />}
    {active && creating && <SearchSetupDialog initial={creating} onClose={() => setCreating(null)}
      onQueued={catalog.queued} onOpenResult={openResult} />}
    {active && !creating && !building && selected && <SearchResultDialog key={`${route.kind}-${route.id}`}
      record={selected} onClose={() => setRouteParams({ version: null, kind: null })} />}
  </section>;
}
