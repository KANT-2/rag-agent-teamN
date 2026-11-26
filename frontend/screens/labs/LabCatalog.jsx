import { VersionStory } from '../../components/VersionStory.jsx';
import { RenameButton } from '../../components/RenameButton.jsx';
import { ImportBadge, RemoteResultTools } from '../../components/remote-sync/RemoteSync.jsx';
import { defaultConfig } from '../../lib/resources.js';
import { NoSearchResults } from "../../components/SearchInput.jsx";
import { numberStory } from '../../lib/number-story.js';
/** PDF, 청킹, 임베딩, 검색 화면이 함께 쓰는 버전 목록: 필터, 쪽 이동, 새로 만들기 대화상자, 주소의 선택 버전. */
import { Children, useState } from "react";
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
  const paging = useCatalogPaging(8, active);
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

/** 주소의 version, kind 가 이 화면에서 열 수 있는 결과면 { id, kind } */
export function routeVersion(params, kinds, defaultKind) {
  const id = params.get("version");
  const kind = params.get("kind") || defaultKind;
  return id && kinds.has(kind) ? { id, kind } : null;
}

/** 목록 블록: 제목, 개수, 필터, 불러오기 상태, 표(children), 쪽 이동 */
export function LabCatalogSection({ catalog, label, heading, filterLabel, placeholder, filters, loadingText, emptyText,
  pagerLabel, children }) {
  const { list, paging, total, records } = catalog;
  return <section className="block" aria-label={label}>
    <div className="block-head">
      <h2>{heading}</h2>
      {list.data && <span className="small faint">{total.toLocaleString("ko")}묶음  결과 {(list.data.record_total ?? total).toLocaleString("ko")}개</span>}
    </div>
    <CatalogFilters label={filterLabel} placeholder={placeholder} paging={paging} filters={catalog.filters} onFilter={catalog.filter}>
      {filters}
    </CatalogFilters>
    <LoadState loading={list.loading && !list.data} error={list.error} retry={list.reload}>{loadingText}</LoadState>
    <div className="catalog-results" aria-busy={list.loading}>
    {children}
    {list.data && !records.length && !list.loading && !list.error && <div className="empty-journey"><p>{paging.query ? "검색 결과가 없어요." : emptyText+" 작업을 시작하면 여기에 결과가 쌓여요."}</p>{paging.query ? <Button onClick={paging.clear}>검색어 지우기</Button> : <a className="btn" href="/rag-work">새 작업 시작하기</a>}</div>}
    </div>
    <CatalogPager offset={paging.offset} size={paging.size} total={total} busy={list.loading}
      onPage={paging.setOffset} label={pagerLabel} />
  </section>;
}

// 상세 표에서는 위에 이미 보이는 값(제목, 시각, 상태)을 반복하지 않는다
const SKIP=new Set(['문서명','질문','생성 시각','상태']);
/** 별칭 다음 칸들은 row(record, 열기 버튼)으로 그린다. 완료된 줄은 버튼, 링크 외의 영역에서도 열린다. */
export function CatalogTable({ className, label, columns, records, rowKey, onOpen, onRetry, onRenamed, name, row }) {
  const stage=className.includes('pdf-')?'pdf':className.includes('chunk')?'chunking':className.includes('embedding')?'embedding':'retrieval';
  const [selectedKey,setSelectedKey]=useState(null);
  const all=records.flatMap(record=>[record,...(record.members || []).slice(1)]);
  const selected=all.find(record=>rowKey(record)===selectedKey) || records[0];
  const filesOf=record=>record.documents?.length ? record.documents : (record.filename || '').split(',').map(s=>s.trim()).filter(Boolean);
  const subjectOf=record=>{const files=filesOf(record);return record.question || (files.length>1 ? `문서 ${files.length}개` : files[0] || '준비한 문서');};
  // 직접 붙인 별칭이 있으면 그 이름을 제목으로, 없으면 문서, 질문을 제목으로
  const titleOf=record=>record.alias_set && record.alias ? record.alias : subjectOf(record);
  function resultRow(record, members) {
    const count=record.vector_count != null ? `검색 조각 ${record.vector_count.toLocaleString('ko')}개` : record.chunk_count != null ? `조각 ${record.chunk_count.toLocaleString('ko')}개` : record.page_count != null ? `${record.page_count}쪽` : record.hit_count != null ? `후보 ${record.hit_count}개` : '';
    const current=selected && rowKey(selected)===rowKey(record);
    return <li key={rowKey(record)} className="version-card compact-version" data-record={record.record_id} data-members={members?.length>1 ? members.length-1 : undefined} aria-current={current?'true':undefined}>
      <button type="button" className="version-row-main version-row-select" onClick={()=>setSelectedKey(rowKey(record))}>
        <span className="version-row-title"><strong>{titleOf(record)}{record.model && `  ${shortModel(record.model)}`}{record.chunk_size && `  조각 ${record.chunk_size}자`}</strong><span className="small faint">{record.alias_set && `${subjectOf(record)}  `}{creatorLabel(record)}  {fmtTime(record.created_at)}{count && `  ${count}`}{record.method_label && `  ${record.method_label}`}{record.provenance && '  로컬에서 가져옴'}{members?.length>1 && `  결과 ${members.length}개`}</span>{record.purpose && <span className="row-purpose">{record.purpose}</span>}</span>
        <StatusTag status={record.status}/>
      </button>
    </li>;
  }
  function detail(record) {
    if (!record) return null;
    const ready=record.status==='done', files=filesOf(record);
    const siblings=(records.find(group=>group.members?.some(member=>rowKey(member)===rowKey(record)))?.members) || [];
    return <aside className="catalog-detail" aria-label="고른 결과" data-record={record.record_id}>
      <h3>{titleOf(record)}</h3>
      <p className="small faint">{creatorLabel(record)}  {fmtTime(record.created_at)}{record.model && `  ${shortModel(record.model)}`}</p>
      <div className="actions"><Button className="btn btn-primary card-open-result" disabled={!ready} onClick={()=>onOpen(record)}>결과 보기</Button>
        {onRenamed && <RenameButton key={rowKey(record)} label="결과" name={record.alias} maxLength={120}
          path={`/data/versions/${stage === 'retrieval' ? 'search' : stage}/alias`}
          body={alias => ({kind:record.kind,record_id:record.record_id,filename:record.filename,alias})} onSaved={onRenamed} />}
        {ready && <RemoteResultTools kind={stage==='pdf'?'parsing':stage==='retrieval'?'search':stage} recordId={record.record_id} recordKind={record.kind} provenance={record.provenance || null} showBadge={false}/>}
        {record.status==='failed' && onRetry && <Button onClick={()=>onRetry(record)}>설정 확인하고 다시 실행</Button>}</div>
      <ImportBadge source={record.provenance}/>
      {files.length>1 && <p><strong>사용 문서</strong>  {files.join(', ')}</p>}
      {record.purpose && <p><strong>확인하고 싶은 것</strong>  {record.purpose}</p>}
      {siblings.length>1 && <section className="version-members" aria-label="같은 입력의 결과"><h4>{stage==='retrieval'?'이 실행의 검색 단계':'같은 입력으로 만든 결과'} {siblings.length}개</h4><ul>{siblings.map(member=>resultRow(member))}</ul></section>}
      <VersionStory stage={stage} record={record}/>
      <table className="version-facts version-catalog-table version-technical" aria-label="세부 정보"><tbody>
        <tr><th scope="row">별칭</th><td className="version-alias">{record.alias}</td></tr>
        {Children.toArray(row(record,name(record)).props.children).map((cell,i)=>SKIP.has(columns[i]) ? null : <tr key={columns[i]}><th scope="row">{columns[i]}</th>{cell}</tr>)}
      </tbody></table>
    </aside>;
  }
  return <div className="catalog-split">
    <ul className="version-cards compact-versions" aria-label={label}>{records.map(record=><li className="version-group" key={rowKey(record)}><ul>{resultRow(record, record.members)}</ul></li>)}</ul>
    {detail(selected)}
  </div>;
}
