import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api.js";
import { useAsync, useReplayContent } from "../lib/hooks.js";
import { setRouteParams } from "../lib/router.js";
import { EmbeddingCoordinates } from "./EmbeddingCoordinates.jsx";
import { VectorHeatmap } from "./EvidenceCharts.jsx";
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

export function Chunks({ id, info, params, active }) {
  const [settings, setSettings] = useState(false);
  const query = params.get("chunkSearch") ?? params.get("q") ?? "";
  const defaultLevel = query || params.has("allChunkLevels") ? "" : info.config?.indexes?.[0]?.level || "";
  const level = params.get("chunkLevel") ?? defaultLevel;
  const selected = (positiveInteger(params.get("chunk")) || 1) - 1;
  const offset = pageOffset(selected, PAGE_SIZE);
  const data = useReplayContent(id, "chunks", { q: query, level, offset, limit: PAGE_SIZE });
  const rows = data.data?.items || [], total = data.data?.total;
  const chunk = rows[selected - offset];
  const select = index => setRouteParams({ chunk: index + 1, chunkPage: null });
  function changeFilter(nextQuery, nextLevel) {
    setRouteParams({ chunkSearch: nextQuery, q: null, chunkLevel: nextLevel, allChunkLevels: nextLevel ? null : 1,
      chunk: null, chunkPage: null });
  }
  useEffect(() => {
    if (active && total != null && selected >= Math.max(1, total)) select(Math.max(0, total - 1));
  }, [active, selected, total]);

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
    <ReaderToolbar active={active} search={{ label: "청크 검색", placeholder: "본문·ID·문서", value: query,
      onChange: next => changeFilter(next, level) }} count={total == null ? "—" : number(total) + "개"}>
      <Field label="청크 종류"><Select value={level} onChange={event => changeFilter(query, event.target.value)}>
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
  if (!blocks.length) return <Empty>이 페이지에 저장된 의미 블록이 없습니다.</Empty>;
  return <div className="block-structure-list reader-scroll">
    {blocks.map((block, i) => <article key={i}>
      <span className="block-index">{i + 1}</span>
      <div><Tag>{blockKinds[block.kind] || block.kind}</Tag><DocumentText text={block.text}/>
        {block.applicable_models?.length > 0 && <p className="block-condition">적용 모델: {block.applicable_models.join(", ")}</p>}
      </div>
    </article>)}
  </div>;
}

function ParsedDetail({ data, item, mode, page }) {
  if (data.loading || data.error) return <LoadState {...data} retry={data.reload}>파싱된 페이지를 읽는 중입니다.</LoadState>;
  if (!item) return <Empty><strong>PDF {page}쪽의 파싱 결과가 없습니다.</strong>
    <p>이 기록에는 일부 페이지만 파싱되어 있습니다. 원본 PDF에서 해당 쪽을 확인할 수 있습니다.</p></Empty>;
  if (mode === "structure") return <BlockStructure blocks={item.blocks || []}/>;
  return <div className="parsed-page-body reader-scroll"><ParsedBlocks item={item}/></div>;
}

export function Documents({ id, info, params, active }) {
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
  // An unparsed physical page can fall between two entries in a sparse outline.
  const preceding = selected < 0 ? filtered.findLastIndex(row => row.pdf_page < page) : selected;
  const offset = pageOffset(preceding, PAGE_SIZE);
  const role = row => pageRoles[row?.role] || "파싱 페이지";
  const currentRow = navigation.find(row => row.pdf_page === page);
  const items = filtered.slice(offset, offset + PAGE_SIZE).map(row => ({
    key: row.pdf_page, eyebrow: `${role(row)} · PDF ${row.pdf_page}쪽`,
    title: row.title || `PDF ${row.pdf_page}쪽`, note: sourceFile,
  }));
  const choosePage = next => setRouteParams({ document: sourceFile, page: next });
  useEffect(() => {
    if (active && maxPage && page > maxPage) setRouteParams({ document: sourceFile, page: maxPage });
  }, [active, page, maxPage, sourceFile]);

  return <Panel>
    <SectionHeading title="파싱 결과와 원본 PDF" description="문서와 실제 PDF 쪽을 고르면 파싱된 내용과 원본 페이지를 함께 확인합니다.">
      <Button onClick={() => setSettings(true)}>파싱 설정</Button>
    </SectionHeading>
    <ReaderToolbar active={active} search={{ label: "파싱 페이지 찾기", placeholder: "제목·쪽 번호", value: query,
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
        <ParsedDetail key={page} data={data} item={item} mode={mode} page={page}/>
      </>}
    </SourceReader>
    <Modal size="wide" id="parsing-settings" open={settings} title="실행에 사용한 파싱 설정" onClose={() => setSettings(false)}>
      <SettingsInspector config={info.config} initial="parse"/>
    </Modal>
  </Panel>;
}

const VECTOR_PAGE_SIZE = 5;
const vectorViews = [["input", "임베딩 입력"], ["distribution", "벡터 분포"], ["values", "실제 수치"]];

function VectorBody({ view, vector, meta, row }) {
  if (view === "values") return <div className="vector-values reader-scroll">
    {vector.map((n, i) => <span key={i}><small>{i}</small>{n.toPrecision(5)}</span>)}
  </div>;
  if (view === "distribution") {
    const norm = Math.sqrt(vector.reduce((sum, n) => sum + n * n, 0));
    return <div className="vector-distribution-view">
      <VectorHeatmap vector={vector} row={row} interactive/>
      <dl className="stage-facts">
        <div><dt>L2 norm</dt><dd>{norm.toFixed(5)}</dd></div>
        <div><dt>최솟값</dt><dd>{Math.min(...vector).toFixed(5)}</dd></div>
        <div><dt>최댓값</dt><dd>{Math.max(...vector).toFixed(5)}</dd></div>
      </dl>
    </div>;
  }
  return <div className="reader-scroll embedding-input">{meta?.embedding_text === ""
    ? <p className="proof-caption">저장된 임베딩 입력은 빈 문자열입니다.</p>
    : <DocumentText text={meta?.embedding_text ?? "이 파일에는 임베딩 입력 본문 연결 정보가 없습니다."}/>}
  </div>;
}

function vectorNumber(query) {
  const match = /^#?(\d+)$/.exec(query.trim());
  return match && positiveInteger(match[1]);
}

export function Vectors({ id, files, info, params, active }) {
  const toolbar = useRef(null);
  const paths = Object.keys(files).filter(p => p.endsWith(".npy"));
  const path = paths.includes(params.get("vectorFile")) ? params.get("vectorFile") : paths[0];
  const query = params.get("vectorSearch") || "";
  const match = vectorNumber(query);
  const row = (match || positiveInteger(params.get("vector")) || 1) - 1;
  const offset = pageOffset(row, VECTOR_PAGE_SIZE);
  const data = useAsync(signal => api(`/replays/${id}/vectors`, { signal, query: { path, offset, limit: VECTOR_PAGE_SIZE } }),
    [id, path, offset], { enabled: Boolean(path), keep: false });
  const result = data.data, total = result?.rows ?? result?.shape[0];
  const view = vectorViews.some(([key]) => key === params.get("vectorView")) ? params.get("vectorView") : "input";
  const vector = !query || match ? result?.items[row - offset] : undefined;
  const meta = result?.metadata?.[row - offset];
  const model = info.config?.indexes?.find(index => index.name === meta?.index)?.embedder?.params?.model;
  const select = index => setRouteParams({ vector: index + 1, vectorSearch: null, vectorPage: null });
  useEffect(() => {
    if (active && !query && total != null && row >= Math.max(1, total)) select(Math.max(0, total - 1));
  }, [active, row, total, query]);

  const items = (result?.items || []).flatMap((values, i) => {
    const index = offset + i, entry = result.metadata?.[i];
    if (query && (!vector || row !== index)) return [];
    return [{
      key: index, eyebrow: [`벡터 #${index + 1}`, sourcePages(entry)].filter(Boolean).join(" · "),
      title: entry?.section_title || entry?.source_file || "저장된 벡터", note: entry?.source_file || result.dtype,
      mark: <VectorHeatmap vector={values} row={index}/>,
    }];
  });
  const count = result ? `벡터 ${query ? items.length + " / " : ""}${number(total)}개 · ${number(result.shape[1])}차원 · ${result.dtype}` : "—";
  function search(value) {
    const n = vectorNumber(value);
    setRouteParams({ vectorSearch: value, vectorPage: null, ...(n && n <= total ? { vector: n } : {}) });
  }

  return <Panel className="vector-comparison">
    <SectionHeading title="임베딩 입력과 실제 문서 비교" description="벡터를 고르면 임베딩에 넣은 정확한 본문과 원문 페이지를 함께 볼 수 있습니다.">
      {path && <Button href={`/api/replays/${encodeURIComponent(id)}/files/${path}`} download>벡터 파일 받기</Button>}
    </SectionHeading>
    {path && <EmbeddingCoordinates id={id} path={path} selectedRow={Math.min(row, Math.max(0, (total ?? row + 1) - 1))}
      onSelectRow={select} vector={vector} selectedMetadata={meta} assetBytes={files[path]?.bytes} vectorCount={total??(path==="index/vectors.npy"?info.processing_summary?.vectors:null)}
      onCompare={() => toolbar.current?.scrollIntoView({ block: "start" })}/>}
    <div ref={toolbar} className="reader-tools-anchor">
      <ReaderToolbar active={active} search={{ label: "벡터 검색", placeholder: "벡터 번호", inputMode: "numeric", value: query, onChange: search }} count={count}>
        <Field label="벡터 자료 선택"><Select value={path || ""} onChange={event => setRouteParams({
          vectorFile: event.target.value, vector: null, vectorSearch: null, vectorPage: null,
        })}>
          {paths.map(p => <option value={p} key={p}>{p.replace(/^index\//, "")}</option>)}
        </Select></Field>
      </ReaderToolbar>
    </div>
    <LoadState {...data} retry={data.reload}>벡터와 원문 연결을 읽는 중입니다.</LoadState>
    {(!path || result && !vector) && <Empty>{query ? "해당 번호의 벡터가 없습니다." : "저장된 벡터가 없습니다."}</Empty>}
    <SourceReader label="벡터 목록" items={items} selected={query ? 0 : row} onSelect={select}
      offset={query ? 0 : offset} total={query ? items.length : total} limit={VECTOR_PAGE_SIZE}
      source={comparisonSource(id, info, meta, meta?.embedding_text, params, "vector")} sourceKey={path + row}>
      {vector && <>
        <ReaderHeading eyebrow="저장된 임베딩" title={`벡터 #${row + 1}`} badge={number(result.shape[1]) + "차원"}
          meta={[meta?.source_file || "문서 출처 정보 없음", sourcePages(meta), model].filter(Boolean).join(" · ")}
          tabs={{ label: "벡터 보기", value: view, options: vectorViews,
            onChange: next => setRouteParams({ vectorView: next === "input" ? null : next }) }}/>
        <VectorBody key={row} view={view} vector={vector} meta={meta} row={row}/>
        <footer className="reader-provenance">검색 인덱스 {meta?.index || "—"} · 저장 행 {row}</footer>
      </>}
    </SourceReader>
  </Panel>;
}
