import { useEffect, useRef, useState } from "react";
import { useQueryPage, useReplayContent } from "../lib/hooks.js";
import { setRouteParams } from "../lib/router.js";
import { useSearchQuery } from "../lib/search.js";
import { Field, Select, TextInput } from "./form.jsx";
import { Modal } from "./Modal.jsx";
import { normalizeOriginalDocuments, ParsedBlocks, SourceDocument, useWideDocumentLayout } from "./ParsedPage.jsx";
import { DocumentText } from "./ResultData.jsx";
import { SettingsInspector } from "./SettingsInspector.jsx";
import { Button, Empty, LoadState } from "./ui.jsx";

const CHUNKS_PER_PAGE = 20;
const pageRole = role => ({ cover: "표지", toc: "목차", navigation: "탐색", body: "본문" }[role] || "본문");
const chunkLevel = level => ({ group: "근거 묶음", window: "겹침을 포함한 구간", chunk: "검색 청크" }[level] || level);
const blockKind = { heading: "제목", paragraph: "본문", procedure: "절차", table_row: "표 행", warning: "주의", figure: "그림 설명" };
const panelCopy = {
  parse: { title: "파싱 결과와 원본 PDF", description: "문서와 실제 PDF 쪽을 고르면 파싱된 내용과 원본 페이지를 함께 확인합니다.", settings: "파싱 설정", modalId: "parsing-settings" },
  chunking: { title: "청크와 실제 문서 비교", description: "청크를 고르면 같은 페이지의 파싱 원문 또는 PDF와 나란히 볼 수 있습니다.", settings: "청킹 설정", modalId: "chunk-settings" },
};

function ReaderPanel({ stage, config, toolbar, children }) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const { title, description, settings, modalId } = panelCopy[stage];
  return <section className="panel evidence-v3 document-reader">
    <div className="panel-heading">
      <div><h2>{title}</h2><p>{description}</p></div>
      <Button onClick={() => setSettingsOpen(true)}>{settings}</Button>
    </div>
    <div className="reader-toolbar">{toolbar}</div>
    {children}
    <Modal id={modalId} open={settingsOpen} title={`실행에 사용한 ${settings}`} onClose={() => setSettingsOpen(false)}>
      <SettingsInspector config={config} initial={stage}/>
    </Modal>
  </section>;
}

function ReaderNavigation({ label, previous, next, children }) {
  return <div className="reader-navigation">
    <Button aria-label={`이전 ${label}`} disabled={!previous} onClick={previous}>이전</Button>
    {children}
    <Button aria-label={`다음 ${label}`} disabled={!next} onClick={next}>다음</Button>
  </div>;
}

function ReaderOption({ number, meta, title, source, current, onClick }) {
  return <button type="button" aria-current={current || undefined} onClick={onClick}>
    <span>{number}</span>
    <span className="reader-option-text"><small>{meta}</small><strong title={title}>{title}</strong>
      {source && <small className="reader-filename" title={source}>{source}</small>}
    </span>
  </button>;
}

function ReaderLayout({ label, options, detailRef, children }) {
  return <div className="page-browser">
    <nav className="page-outline" aria-label={label}><div className="page-outline-list">{options}</div></nav>
    <div className="reader-detail" ref={detailRef}>{children}</div>
  </div>;
}

function ReaderComparison({ title, badge, summary, tabs, mode, onMode, showSource, source, children }) {
  return <>
    <header className="document-page-heading">
      <strong>{title}{badge && <span className="subtle-badge">{badge}</span>}</strong><span>{summary}</span>
    </header>
    {tabs.length > 1 && <div className="reader-tabs reader-mode-tabs">
      {tabs.map(([key, label]) => <button type="button" key={key} aria-pressed={mode === key} onClick={() => onMode(key)}>{label}</button>)}
    </div>}
    <div className="reader-columns" data-visible={showSource ? "source" : "result"}>
      <article className="reader-result">{children}</article>
      {source && <aside className="reader-source">{source}</aside>}
    </div>
  </>;
}

function BlockStructure({ blocks }) {
  return <div className="block-structure-list reader-body reader-scroll">
    {blocks.map((block, index) => <article key={index}>
      <span className="block-index">{index + 1}</span>
      <div><span className="subtle-badge">{blockKind[block.kind] || block.kind}</span>
        <DocumentText text={block.text}/>
        {block.applicable_models?.length > 0 && <p className="block-condition">적용 모델: {block.applicable_models.join(", ")}</p>}
      </div>
    </article>)}
  </div>;
}

export function Documents({ id, info }) {
  const originals = normalizeOriginalDocuments(info.original_document_details ?? info.original_documents, id);
  const names = [...new Set([...(info.documents || []).map(d => d.file || d.source_file),
    ...(info.document_stats || []).map(d => d.source_file), ...originals.map(d => d.source_file)].filter(Boolean))];
  const params = new URLSearchParams(location.search);
  const [document, setDocument] = useState(params.get("document") || names.find(n => !/qsg/i.test(n)) || names[0] || "");
  const [page, setPage] = useState(Number(params.get("page")) || 1);
  const [mode, setMode] = useState("parsed");
  const find = useSearchQuery("");
  const wide = useWideDocumentLayout();
  const data = useReplayContent(id, "documents", { document, pdf_page: page }, { keep: true });
  const result = !data.loading && !data.error ? data.data : undefined;
  const outline = result ?? (data.data?.document === document ? data.data : undefined);
  const sourceFile = result?.document || document;
  const maxPage = originals.find(d => d.source_file === sourceFile)?.pages || outline?.pdf_pages_max || 1;
  const item = result?.item || {};
  const navigation = (outline?.navigation || []).filter(n => !find.query || `${n.pdf_page} ${n.title}`.includes(find.query));
  const view = wide && mode === "pdf" ? "parsed" : mode;
  const tabs = [["parsed", "파싱 결과"], ["structure", "블록 구조"]];
  if (!wide) tabs.push(["pdf", "원본 PDF"]);

  useEffect(() => { if (result && page > maxPage) setPage(maxPage); }, [result, page, maxPage]);
  function choosePage(value) {
    const next = Math.max(1, Math.min(maxPage, Math.trunc(Number(value) || 1)));
    setPage(next);
    setRouteParams({ page: next, document: sourceFile });
  }
  function changeDocument(value) {
    setDocument(value);
    setPage(1);
    find.clear();
    setRouteParams({ document: value, page: 1 });
  }

  return <ReaderPanel stage="parse" config={info.config} toolbar={<>
    <Field label="문서"><Select value={sourceFile} onChange={e => changeDocument(e.target.value)}>
      {(outline?.documents || names.map(source_file => ({ source_file }))).map(d => {
        const pages = originals.find(o => o.source_file === d.source_file)?.pages;
        return <option key={d.source_file} value={d.source_file}>{d.source_file}{pages ? ` · ${pages}쪽` : d.pages ? ` · 파싱 ${d.pages}쪽` : ""}</option>;
      })}
    </Select></Field>
    <Field label="파싱 페이지 찾기"><TextInput type="search" {...find.bind} placeholder="제목 또는 쪽 번호 찾기"/></Field>
    <ReaderNavigation label="PDF 페이지" previous={page > 1 ? () => choosePage(page - 1) : undefined}
      next={result && page < maxPage ? () => choosePage(page + 1) : undefined}>
      <label>PDF <input aria-label="PDF 페이지" type="number" min="1" max={maxPage} value={page} onChange={e => choosePage(e.target.value)}/> / {outline ? maxPage : "—"}쪽</label>
    </ReaderNavigation>
  </>}>
    <LoadState loading={data.loading} error={data.error} retry={data.reload}>파싱된 페이지를 읽는 중입니다.</LoadState>
    {outline && <ReaderLayout label="파싱 페이지 목록" options={navigation.length ? navigation.map(n =>
      <ReaderOption key={n.page} number={n.pdf_page} meta={pageRole(n.role)} title={n.title || `PDF ${n.pdf_page}쪽`}
        current={page === n.pdf_page && "page"} onClick={() => choosePage(n.pdf_page)}/>
    ) : <Empty>표시할 페이지가 없습니다.</Empty>}>
      {result && <ReaderComparison title={`PDF ${page}쪽`} badge={item.pdf_page && pageRole(item.page_role)} summary={`${item.blocks?.length || 0}개 의미 블록`}
        tabs={tabs} mode={view} onMode={setMode} showSource={view === "pdf"}
        source={<SourceDocument key={sourceFile} id={id} sourceFile={sourceFile} pages={[page]} selectedPage={page} onPageChange={choosePage}
          originalDocuments={originals} active={wide || view === "pdf"} showModeTabs={false} showPageControls={false}/>}>
        {!item.pdf_page ? <div className="original-unavailable"><strong>PDF {page}쪽의 파싱 결과가 없습니다.</strong>
          <p>이 기록에는 일부 페이지만 파싱되어 있습니다. 원본 PDF에서 해당 쪽을 확인할 수 있습니다.</p></div>
          : view === "structure" ? <BlockStructure blocks={item.blocks || []}/>
          : <div className="reader-body reader-scroll"><ParsedBlocks item={item}/></div>}
      </ReaderComparison>}
    </ReaderLayout>}
  </ReaderPanel>;
}

function ChunkDetail({ id, chunk, originalDocuments }) {
  const wide = useWideDocumentLayout();
  const [mode, setMode] = useState("chunk");
  const view = wide && mode === "chunk" && chunk.source_file ? "pdf" : mode;
  const tabs = wide && chunk.source_file ? [] : [["chunk", "청크"]];
  if (chunk.source_file) tabs.push(["pdf", "원본 PDF"], ["parsed", "파싱 원문"]);
  const pages = chunk.pdf_pages || [];
  const highlight = (chunk.text || "").split("\n").find(t => t.length > 35 && !/^[#|>]/.test(t))?.slice(0, 35) || "";
  return <ReaderComparison title={chunk.section_title || chunkLevel(chunk.level)} badge={chunk.section_title && chunkLevel(chunk.level)}
    summary={`${chunk.token_count?.toLocaleString("ko") ?? "—"}토큰`} tabs={tabs} mode={view} onMode={setMode} showSource={view !== "chunk"}
    source={chunk.source_file && <SourceDocument id={id} sourceFile={chunk.source_file} pages={pages} highlight={highlight}
      originalDocuments={originalDocuments} active={wide || view !== "chunk"} showModeTabs={false} forcedMode={view === "parsed" ? "parsed" : "pdf"}/>}>
    {chunk.source_file && <p className="evidence-source">{chunk.source_file}{pages.length > 0 && ` · PDF ${pages.join(", ")}쪽`}</p>}
    <div className="reader-body reader-scroll"><DocumentText text={chunk.text}/></div>
    <footer className="reader-provenance"><span>{chunkLevel(chunk.level)}</span><span>원문 범위 {chunk.char_start}–{chunk.char_end}</span></footer>
    {!chunk.source_file && <p className="proof-caption">이 파일에는 원문 연결 정보가 없습니다.</p>}
  </ReaderComparison>;
}

export function Chunks({ id, info, initialQuery = "" }) {
  const search = useSearchQuery(initialQuery);
  const [level, setLevel] = useState(initialQuery ? "" : info.config?.indexes?.[0]?.level || "");
  const [selected, setSelected] = useState(0);
  const [offset, setOffset] = useQueryPage(JSON.stringify([search.query, level]));
  const data = useReplayContent(id, "chunks", { q: search.query, offset, limit: CHUNKS_PER_PAGE, level });
  const rows = data.data?.items || [];
  const total = data.data?.total;
  const index = Math.min(selected, rows.length - 1);
  const chunk = rows[index];
  const detail = useRef(null);
  useEffect(() => setSelected(0), [search.query, level]);
  function movePage(start) {
    setOffset(start);
    setSelected(0);
  }
  function chooseChunk(index) {
    setSelected(index);
    if (matchMedia("(max-width:760px)").matches) detail.current?.scrollIntoView({ block: "start" });
  }
  return <ReaderPanel stage="chunking" config={info.config} toolbar={<>
    <Field label="청크 종류"><Select value={level} onChange={e => setLevel(e.target.value)}>
      <option value="">모든 계층</option>
      {(info.config?.chunking?.levels || []).map(l => <option value={l.name} key={l.name}>{chunkLevel(l.name)}</option>)}
    </Select></Field>
    <Field label="청크 검색"><TextInput type="search" {...search.bind} placeholder="청크 본문, ID, 문서명"/></Field>
    <ReaderNavigation label="청크 목록" previous={offset > 0 ? () => movePage(Math.max(0, offset - CHUNKS_PER_PAGE)) : undefined}
      next={offset + CHUNKS_PER_PAGE < total ? () => movePage(offset + CHUNKS_PER_PAGE) : undefined}>
      <span>{total ? `${offset + 1}–${Math.min(offset + CHUNKS_PER_PAGE, total)} / ${total.toLocaleString("ko")}개` : total === 0 ? "0개" : "—"}</span>
    </ReaderNavigation>
  </>}>
    <LoadState loading={data.loading} error={data.error} retry={data.reload}>청크와 출처를 읽는 중입니다.</LoadState>
    {chunk ? <ReaderLayout label="청크 목록" detailRef={detail} options={rows.map((r, i) =>
      <ReaderOption key={r.chunk_id || i} number={offset + i + 1} meta={[chunkLevel(r.level), r.pdf_pages?.length && `PDF ${r.pdf_pages.join(", ")}쪽`].filter(Boolean).join(" · ")}
        title={r.section_title || r.text?.replace(/^#+\s*/, "").slice(0, 75)} source={r.source_file}
        current={i === index} onClick={() => chooseChunk(i)}/>
    )}>
      <ChunkDetail key={chunk.chunk_id || offset + index} id={id} chunk={chunk}
        originalDocuments={info.original_document_details ?? info.original_documents}/>
    </ReaderLayout> : !data.loading && !data.error && <Empty>조건에 맞는 청크가 없습니다.</Empty>}
  </ReaderPanel>;
}
