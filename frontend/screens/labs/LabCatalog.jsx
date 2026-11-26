import { VersionStory } from '../../components/VersionStory.jsx';
import { ImportBadge, RemoteResultTools } from '../../components/remote-sync/RemoteSync.jsx';
import { defaultConfig } from '../../lib/resources.js';
import { settingChangeStory } from '../../lib/setting-story.js';
import { numberStory } from '../../lib/number-story.js';
/** PDF·청킹·임베딩·검색 화면이 함께 쓰는 버전 목록: 필터·쪽 이동·새로 만들기 대화상자·주소의 선택 버전. */
import { useState } from "react";
import { Button, Empty, LoadState, StatusTag } from "../../components/ui.jsx";
import { creatorLabel, fmtTime, shortModel } from "../../lib/format.js";
import { setRouteParams } from "../../lib/router.js";
import { CatalogFilters, CatalogPager, useCatalogList, useCatalogPaging } from "./VersionCatalog.jsx";

/**
 * const catalog = useLabCatalog("/data/versions/pdf", { parser: "", status: "", from: "", to: "" }, active)
 * creating: 열려 있는 '새로 만들기' 대화상자의 초기값 (null 이면 닫힘)
 */
export function useLabCatalog(path, initialFilters, active) {
  const [filters, setFilters] = useState(initialFilters);
  const [creating, setCreating] = useState(null);
  const paging = useCatalogPaging(12, active);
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
    <div className="catalog-results" aria-busy={list.loading}>
    {children}
    {list.data && !records.length && !list.loading && !list.error && <div className="empty-journey"><p>{emptyText} 새로 만들면 이곳에 결과가 쌓여요.</p><Button onClick={() => catalog.setCreating({})}>첫 결과 만들기</Button></div>}
    </div>
    <CatalogPager offset={paging.offset} size={paging.size} total={total} busy={list.loading}
      onPage={paging.setOffset} label={pagerLabel} />
  </section>;
}

/** 별칭 다음 칸들은 row(record, 열기 버튼)으로 그린다. 완료된 줄은 버튼·링크 외의 영역에서도 열린다. */
export function CatalogTable({ className, label, columns, records, rowKey, onOpen, onRetry, name, row }) {
  const base=defaultConfig.use().data;
  return <ul className="version-cards" aria-label={label}>{records.map(record => {
    const stage=className.includes('pdf-')?'pdf':className.includes('chunk')?'chunking':className.includes('embedding')?'embedding':'retrieval';
    const ready=record.status==='done';
    const files=record.documents?.length ? record.documents : (record.filename || '').split(',').map(s=>s.trim()).filter(Boolean);
    const title=record.question || (files.length>1 ? `문서 ${files.length}개${record.model ? ' · '+shortModel(record.model) : ''}` : files[0] || '준비한 문서');
    const config=record.parse || record.chunking || record.embed || (record.top_k!=null?{top_k:record.top_k}:{});
    const baseline=record.parse?base?.parse:record.chunking?base?.chunking:record.top_k!=null?{top_k:base?.retrieval?.at(-1)?.top_k}:base?.indexes?.at(-1)?.embedder;
    const count=record.vector_count != null ? numberStory('vectors',record.vector_count) : record.chunk_count != null ? `조각 ${record.chunk_count.toLocaleString('ko')}개` : record.page_count != null ? `${record.page_count}쪽` : record.result_count != null ? `찾은 조각 ${record.result_count}개` : '';
    return <li key={rowKey(record)} className="journey-card version-card" data-record={record.record_id}>
      <div className="block-head"><h3><span className="station-symbol" aria-hidden="true"/><span className="version-card-title">{title}</span></h3><StatusTag status={record.status}/></div>
      <p className="small faint">{creatorLabel(record)} · {fmtTime(record.created_at)}{count && ` · ${count}`}</p>
      <ImportBadge source={record.provenance}/>
      <p className="version-setting-story">{base ? settingChangeStory(baseline,config) : '만든 과정에서 바꾼 설정을 확인할 수 있어요.'}</p>
      {files.length>1 && <details className="version-documents"><summary>{files[0]} 외 {files.length-1}개</summary><ul>{files.map(file=><li key={file}>{file}</li>)}</ul></details>}
      <div className="actions">
        <Button className="btn btn-primary btn-sm card-open-result" disabled={!ready} onClick={()=>onOpen(record)}>결과 보기</Button>
        {ready && <RemoteResultTools kind={stage==='pdf'?'parsing':stage==='retrieval'?'search':stage} recordId={record.record_id} recordKind={record.kind} provenance={record.provenance || null} showBadge={false}/>}
        {!ready && <span className="small">{record.status==='failed'?'이 작업이 멈췄어요. 설정을 확인하고 다시 시작하세요.':'준비가 끝나면 결과를 볼 수 있어요.'}</span>}
        {record.status==='failed' && onRetry && <Button onClick={()=>onRetry(record)}>설정 확인하고 다시 실행</Button>}
      </div>
      {record.purpose && <p className="version-purpose">확인하고 싶은 것: {record.purpose}</p>}
      <VersionStory stage={stage} record={record}/>
      <details className="version-technical"><summary>기술 정보</summary><div className="table-wrap"><table className={`data-table version-catalog-table ${className}`}>
        <thead><tr><th>별칭</th><th>작업자</th>{columns.map(column=><th key={column}>{column}</th>)}</tr></thead>
        <tbody><tr><td className="version-alias">{record.alias}</td><td>{creatorLabel(record)}</td>{row(record,name(record))}</tr></tbody>
      </table></div></details>
    </li>;
  })}</ul>;
}
