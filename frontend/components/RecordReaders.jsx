import { useEffect, useState } from "react";
import { useReplayContent } from "../lib/hooks.js";
import { setRouteParams } from "../lib/router.js";
import { Field, Select } from "./form.jsx";
import { Modal } from "./Modal.jsx";
import { ParsedBlocks, normalizeOriginalDocuments } from "./ParsedPage.jsx";
import { DocumentText } from "./ResultData.jsx";
import { SettingsInspector } from "./SettingsInspector.jsx";
import { ReaderHeading, ReaderToolbar, SourceReader } from "./SourceReader.jsx";
import { Button, Empty, LoadState, Panel, SectionHeading, Tag } from "./ui.jsx";

const PAGE_SIZE = 20;
const levelName = level => ({ group: "근거 묶음", window: "겹침을 포함한 구간", chunk: "검색 청크" }[level] || level);
const number = value => value.toLocaleString("ko");

function positiveInteger(value) {
  const n = Number(value);
  return Number.isSafeInteger(n) && n > 0 ? n : undefined;
}

function pageOffset(index, size) {
  return Math.floor(Math.max(0, index) / size) * size;
}

function sourcePages(item) {
  return item?.pdf_pages?.length ? `PDF ${item.pdf_pages.join(", ")}쪽` : "";
}

function comparisonSource(id, info, item, text, params, prefix) {
  return {
    id, sourceFile: item?.source_file, pages: item?.pdf_pages || [],
    originalDocuments: info.original_document_details ?? info.original_documents,
    highlight: text?.split("\n").find(line => line.length > 35 && !/^[#|>]/.test(line))?.slice(0, 35),
    selectedPage: positiveInteger(params.get(prefix + "Page")),
    onPageChange: page => setRouteParams({ [prefix + "Page"]: page }),
    mode: params.get(prefix + "Source") === "parsed" ? "parsed" : "pdf",
    onModeChange: mode => setRouteParams({ [prefix + "Source"]: mode === "pdf" ? null : mode }),
  };
}

export function Chunks({ id, info, params }) {
  const [settings, setSettings] = useState(false);
  const query = params.get("q") || "";
  const defaultLevel = query ? "" : info.config?.indexes?.[0]?.level || "";
  const filter = params.get("chunkLevel") ?? defaultLevel;
  const level = filter === "all" ? "" : filter;
  const selected = (positiveInteger(params.get("chunk")) || 1) - 1;
  const offset = pageOffset(selected, PAGE_SIZE);
  const data = useReplayContent(id, "chunks", { q: query, level, offset, limit: PAGE_SIZE });
  const rows = data.data?.items || [], total = data.data?.total;
  const chunk = rows[selected - offset];
  const select = index => setRouteParams({ chunk: index + 1, chunkPage: null });
  const changeFilter = updates => setRouteParams({ chunk: null, chunkPage: null, ...updates });
  useEffect(() => {
    if (total != null && selected >= Math.max(1, total)) select(Math.max(0, total - 1));
  }, [selected, total]);

  const items = rows.map((row, i) => ({
    key: row.chunk_id || offset + i,
    eyebrow: [levelName(row.level), sourcePages(row)].filter(Boolean).join(" · "),
    title: row.section_title || row.text?.replace(/^#+\s*/, "").slice(0, 75),
    note: row.source_file,
  }));

  return <Panel>
    <SectionHeading title="청크와 실제 문서 비교" description="청크를 고르면 같은 페이지의 파싱 원문 또는 PDF와 나란히 볼 수 있습니다.">
      <Button onClick={() => setSettings(true)}>청킹 설정</Button>
    </SectionHeading>
    <ReaderToolbar search={{ label: "청크 검색", placeholder: "본문, ID, 문서명", value: query,
      onChange: q => changeFilter({ q, chunkLevel: level || "all" }) }} count={total == null ? "—" : number(total) + "개"}>
      <Field label="청크 종류"><Select value={level} onChange={event => changeFilter({ chunkLevel: event.target.value || "all" })}>
        <option value="">모든 계층</option>
        {(info.config?.chunking?.levels || []).map(({ name }) => <option key={name} value={name}>{levelName(name)}</option>)}
      </Select></Field>
    </ReaderToolbar>
    <LoadState {...data} retry={data.reload}>청크와 출처를 읽는 중입니다.</LoadState>
    {total === 0 && <Empty>조건에 맞는 청크가 없습니다.</Empty>}
    <SourceReader label="청크 목록" items={items} selected={selected} onSelect={select}
      offset={offset} total={total} limit={PAGE_SIZE} sourceKey={selected}
      source={comparisonSource(id, info, chunk, chunk?.text, params, "chunk")}>
      {chunk && <>
        <ReaderHeading eyebrow="생성된 청크" title={chunk.section_title || levelName(chunk.level)}
          badge={(chunk.token_count == null ? "—" : number(chunk.token_count)) + "토큰"}
          meta={[chunk.source_file, sourcePages(chunk)].filter(Boolean).join(" · ")}/>
        <div className="chunk-body reader-scroll" key={chunk.chunk_id}><DocumentText text={chunk.text}/></div>
        <footer className="reader-provenance"><span>{levelName(chunk.level)}</span><span>원문 범위 {chunk.char_start}–{chunk.char_end}</span></footer>
      </>}
    </SourceReader>
    <Modal size="wide" id="chunk-settings" open={settings} title="실행에 사용한 청킹 설정" onClose={() => setSettings(false)}>
      <SettingsInspector config={info.config} initial="chunking"/>
    </Modal>
  </Panel>;
}

const pageRoles = { cover: "표지", toc: "목차", navigation: "탐색", body: "본문" };
const blockKinds = { heading: "제목", paragraph: "본문", procedure: "절차", table_row: "표 행", warning: "주의", figure: "그림 설명" };

function BlockStructure({ blocks }) {
  return <div className="block-structure-list reader-scroll">
    {blocks.map((block, i) => <article key={i}>
      <span className="block-index">{i + 1}</span>
      <div><Tag>{blockKinds[block.kind] || block.kind}</Tag><DocumentText text={block.text}/>
        {block.applicable_models?.length > 0 && <p className="block-condition">적용 모델: {block.applicable_models.join(", ")}</p>}
      </div>
    </article>)}
  </div>;
}

export function Documents({ id, info, params }) {
  const [settings, setSettings] = useState(false);
  const originals = normalizeOriginalDocuments(info.original_document_details ?? info.original_documents, id);
  const names = [...new Set([
    ...(info.documents || []).map(doc => doc.file || doc.source_file),
    ...(info.document_stats || []).map(doc => doc.source_file),
    ...originals.map(doc => doc.source_file),
  ].filter(Boolean))];
  const document = params.get("document") || names.find(name => !/qsg/i.test(name)) || names[0] || "";
  const page = positiveInteger(params.get("page")) || 1;
  const query = params.get("pageSearch") || "";
  const mode = params.get("parseView") === "structure" ? "structure" : "parsed";
  const data = useReplayContent(id, "documents", { document, pdf_page: page }, { keep: true });
  const result = data.data;
  const sourceFile = document || result?.document;
  // Keep the list and PDF controls mounted while a different page of this document loads.
  const current = result?.document === sourceFile ? result : null;
  const original = originals.find(doc => doc.source_file === sourceFile);
  const maxPage = original?.pages || current?.pdf_pages_max;
  const item = current?.item?.pdf_page === page ? current.item : null;
  const documents = result?.documents || names.map(source_file => ({ source_file }));
  const navigation = current?.navigation ?? Array.from({ length: current ? maxPage || 0 : 0 }, (_, i) => ({ pdf_page: i + 1 }));
  const filtered = navigation.filter(row => `${row.pdf_page} ${row.title || ""}`.toLowerCase().includes(query.trim().toLowerCase()));
  const selected = filtered.findIndex(row => row.pdf_page === page);
  const offset = pageOffset(selected, PAGE_SIZE);
  const role = row => pageRoles[row?.role] || "파싱 페이지";
  const currentRow = navigation.find(row => row.pdf_page === page);
  const items = filtered.slice(offset, offset + PAGE_SIZE).map(row => ({
    key: row.pdf_page, eyebrow: `${role(row)} · PDF ${row.pdf_page}쪽`,
    title: row.title || `PDF ${row.pdf_page}쪽`, note: sourceFile,
  }));
  const choosePage = next => setRouteParams({ document: sourceFile, page: next });
  useEffect(() => {
    if (maxPage && page > maxPage) setRouteParams({ document: sourceFile, page: maxPage });
  }, [page, maxPage, sourceFile]);

  return <Panel>
    <SectionHeading title="파싱 결과와 원본 PDF" description="문서와 실제 PDF 쪽을 고르면 파싱된 내용과 원본 페이지를 함께 확인합니다.">
      <Button onClick={() => setSettings(true)}>파싱 설정</Button>
    </SectionHeading>
    <ReaderToolbar search={{ label: "파싱 페이지 찾기", placeholder: "제목 또는 쪽 번호", value: query,
      onChange: pageSearch => setRouteParams({ pageSearch }) }} count={current ? number(filtered.length) + "쪽" : "—"}>
      <Field label="문서"><Select value={sourceFile || ""} onChange={event => setRouteParams({ document: event.target.value, page: 1, pageSearch: null })}>
        {documents.map(doc => {
          const pages = originals.find(entry => entry.source_file === doc.source_file)?.pages;
          const count = pages ? ` · ${pages}쪽` : doc.pages ? ` · 파싱 ${doc.pages}쪽` : "";
          return <option key={doc.source_file} value={doc.source_file}>{doc.source_file}{count}</option>;
        })}
      </Select></Field>
    </ReaderToolbar>
    {!current && <LoadState {...data} retry={data.reload}>파싱된 페이지를 읽는 중입니다.</LoadState>}
    {!sourceFile && result && <Empty>이 기록에 파싱된 문서가 없습니다.</Empty>}
    <SourceReader label="파싱 페이지 목록" items={items} selected={selected} offset={offset} total={filtered.length}
      limit={PAGE_SIZE} onSelect={i => choosePage(filtered[i].pdf_page)} emptyList="조건에 맞는 파싱 페이지가 없습니다."
      source={{ id, sourceFile, originalDocuments: current?.original ? [current.original] : originals,
        selectedPage: page, onPageChange: choosePage, pageCount: maxPage, showModeTabs: false }}>
      {sourceFile && current && <>
        <ReaderHeading eyebrow={`${pageRoles[item?.page_role] || role(currentRow)} · PDF ${page}쪽`}
          title={currentRow?.title || item?.section_path?.at(-1) || `PDF ${page}쪽`}
          badge={data.loading ? "—" : `${number(item?.blocks?.length || 0)}개 의미 블록`}
          meta={[sourceFile, item?.printed_page && `인쇄 쪽 번호 ${item.printed_page}`].filter(Boolean).join(" · ")}
          tabs={{ label: "문서 보기", value: mode, onChange: view => setRouteParams({ parseView: view === "parsed" ? null : view }),
            options: [["parsed", "파싱 결과"], ["structure", "블록 구조"]] }}/>
        <LoadState {...data} retry={data.reload}>파싱된 페이지를 읽는 중입니다.</LoadState>
        {!data.loading && !data.error && (item
          ? mode === "structure" ? <BlockStructure blocks={item.blocks || []}/> : <div className="parsed-page-body reader-scroll" key={page}><ParsedBlocks item={item}/></div>
          : <Empty><strong>PDF {page}쪽의 파싱 결과가 없습니다.</strong><p>이 기록에는 일부 페이지만 파싱되어 있습니다. 원본 PDF에서 해당 쪽을 확인할 수 있습니다.</p></Empty>)}
      </>}
    </SourceReader>
    <Modal size="wide" id="parsing-settings" open={settings} title="실행에 사용한 파싱 설정" onClose={() => setSettings(false)}>
      <SettingsInspector config={info.config} initial="parse"/>
    </Modal>
  </Panel>;
}
