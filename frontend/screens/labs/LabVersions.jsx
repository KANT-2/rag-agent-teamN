import { useEffect, useId, useRef, useState } from "react";
import { Button, LoadState } from "../../components/ui.jsx";
import { api, qs } from "../../lib/api.js";
import { fmtMs, fmtRatio, fmtTime } from "../../lib/format.js";
import { useAction, useAsync, useCompactLayout } from "../../lib/hooks.js";
import { useOperatorLabels } from "../../lib/resources.js";
import { href, navigate, parseHash, setRouteParams, useRoute } from "../../lib/router.js";
import { createStore, useStore } from "../../lib/store.js";
import { STAGE_SETTING_LABELS, stageSettingSummary } from "../../lib/stage-settings.js";
import { ChunkPage, ParsedPage, RankedHits, SimilarityTable, WorkResultBody } from "../workbench/WorkResults.jsx";
import { workPath, WORK_PAGE_SIZE } from "../workbench/work-api.js";
const PAGE_SIZE = 8;
const STAGE_LABEL = { pdf: "PDF 파싱", chunking: "청킹", embedding: "임베딩", retrieval: "검색" };
const revisions = createStore({});

export function refreshLabVersions(stage) {
  revisions.set((prior) => ({ ...prior, [stage]: (prior[stage] || 0) + 1 }));
}

export function openLabVersion(stage, recordId, kind = "preview") {
  const params = { version: recordId, kind };
  if (parseHash().view === stage) setRouteParams(params);
  else navigate(stage, params);
}

function resultPath(stage, record, position = {}) {
  return `/labs/history/${stage}/result${qs({
    kind: record.kind, record_id: record.record_id, pdf_page: position.page, offset: position.offset,
    limit: position.limit || WORK_PAGE_SIZE,
  })}`;
}

function DocumentNavigation({ page, total, load }) {
  const [value, setValue] = useState(String(page));
  if (total <= 1) return null;
  return (
    <form className="actions work-pdf-navigation" onSubmit={(event) => {
      event.preventDefault();
      load(Number(value));
    }}>
      <button className="btn btn-sm" type="button" disabled={page <= 1} onClick={() => load(page - 1)}>이전 쪽</button>
      <label>PDF <input type="number" min={1} max={total} step={1} value={value} required
        onChange={(event) => setValue(event.target.value)} /></label>
      <span className="small faint">/ {total}쪽</span>
      <button className="btn btn-sm" type="submit">이동</button>
      <button className="btn btn-sm" type="button" disabled={page >= total} onClick={() => load(page + 1)}>다음 쪽</button>
    </form>
  );
}

function historySource(filename, { workId, image, goTo } = {}) {
  return {
    filename,
    image: (page, sourceFile = filename) => image || (workId ? `/api${workPath(workId)}/pages/${page}/image`
      : `/api/documents/${encodeURIComponent(sourceFile)}/pages/${page}/image`),
    goTo,
  };
}

function HistoryResult({ stage, response, offset, turn }) {
  const { label, catalog } = useOperatorLabels();
  const { result, inputs = {}, kind } = response;
  const jump = (page) => turn(page, 0);
  if (["work", "version", "index"].includes(kind)) {
    const step = response.step || { pdf: "parse", chunking: "chunking", embedding: "embed" }[stage];
    const source = historySource(response.source_file || result.document?.source_file, { workId: response.work_id, goTo: jump });
    const { pdf, total } = result;
    return (
      <div className="form-stack">
        {result.config && <p className="small faint">{stageSettingSummary(step, result.config, catalog)}</p>}
        {pdf && <DocumentNavigation key={pdf.page} page={pdf.page} total={pdf.page_count} load={jump} />}
        <WorkResultBody stage={step} result={result} offset={offset} source={source} />
        {total > WORK_PAGE_SIZE && <div className="actions">
          <button type="button" className="btn btn-sm" disabled={offset === 0}
            onClick={() => turn(pdf?.page, offset - WORK_PAGE_SIZE)}>이전 항목</button>
          <span className="small faint">{offset + 1}–{Math.min(offset + WORK_PAGE_SIZE, total)} / {total}</span>
          <button type="button" className="btn btn-sm" disabled={offset + WORK_PAGE_SIZE >= total}
            onClick={() => turn(pdf?.page, offset + WORK_PAGE_SIZE)}>다음 항목</button>
        </div>}
      </div>
    );
  }
  if (stage === "pdf") {
    const { page, images, links, image } = result;
    const archived = kind === "archive";
    const source = historySource(page.source_file, { image,
      goTo: archived ? jump : (next) => navigate("pdf", { doc: page.source_file, page: next }),
    });
    return (
      <div className="form-stack">
        {(inputs.parse || inputs.parser) && <p className="small faint">
          {label("parse", inputs.parse?.op || inputs.parser)}</p>}
        {archived && response.page_count && <DocumentNavigation key={page.pdf_page} page={page.pdf_page}
          total={response.page_count} load={jump} />}
        <ParsedPage result={{ pdf: { page: page.pdf_page, text: page.text, printed_page: page.printed_page },
          rows: [{ ...page, images: images || page.images, links: links || page.links }] }} source={source} />
      </div>
    );
  }
  if (stage === "chunking") {
    const rows = result.levels.flatMap((level) => result.by_level[level] || []);
    return <ChunkPage result={{ pdf: { page: inputs.page, text: result.page_text, page_start: result.page_start,
      page_end: result.page_end }, config: inputs.chunking, rows, total: rows.length }}
      source={historySource(inputs.filename, { image: result.image })} />;
  }
  if (stage === "embedding") {
    return (
      <div className="form-stack">
        <p className="small faint">{result.model} · {result.dim}차원</p>
        {inputs.query && <p>{inputs.query}</p>}
        <SimilarityTable labels={inputs.texts.map((_, i) => `T${i + 1}`)} similarity={result.similarity} />
        <details><summary>벡터 앞 8차원</summary>
          <pre className="code-box">{result.vectors.map((vector, i) =>
            `T${i + 1}  ${vector.slice(0, 8).map((value) => value.toFixed(4)).join(", ")}`).join("\n")}</pre>
        </details>
        <ol className="rows">{inputs.texts.map((text, i) => <li key={i}>
          <strong>T{i + 1}{result.query_similarity && ` · 질문 유사도 ${fmtRatio(result.query_similarity[i])}`}</strong>
          <p>{text}</p>
        </li>)}</ol>
      </div>
    );
  }
  const hits = result.retrieval || [];
  return (
    <div className="form-stack">
      <p>{result.question || inputs.question}</p>
      <p className="small faint">{hits.length}건 · {fmtMs(result.total_ms)}</p>
      <RankedHits hits={hits} version={result.index_version} />
    </div>
  );
}

function VersionDetails({ response, selection }) {
  const { label } = useOperatorLabels();
  const settings = response.settings || {};
  const parse = settings.parse || (response.step === "parse" ? settings : null);
  const embedder = settings.embed;
  return <div className="form-stack">
    <div className="small faint">버전 <code>{selection.record_id}</code></div>
    {parse?.op && <p className="small">PDF 파서 · {label("parse", parse.op)}</p>}
    {embedder?.op && <p className="small">임베딩 · {embedder.params?.model || label("embed", embedder.op)}
      {settings.level && ` · ${settings.level}`}</p>}
    {response.parents?.length > 0 && <div className="actions">
      {response.parents.map((parent) => (
        <VersionLink key={`${parent.stage}-${parent.record_id}`} record={parent} />
      ))}
    </div>}
    {Object.keys(settings).length > 0 && <details><summary>실행 설정</summary>
      <pre className="code-box">{JSON.stringify(settings, null, 2)}</pre>
    </details>}
  </div>;
}

export function VersionLink({ record }) {
  return <a className="btn btn-sm" href={href(record.stage, { version: record.record_id, kind: record.kind })}>
    {STAGE_LABEL[record.stage]} 버전 · {record.record_id}
  </a>;
}

function VersionList({ stage, active, reusablePdf = false, selected, onSelect, disabled = false }) {
  const [offset, setOffset] = useState(0);
  const revision = useStore(revisions)[stage];
  const path = `/labs/history/${stage}${qs({ offset, limit: PAGE_SIZE, reusable_pdf: reusablePdf })}`;
  const list = useAsync((signal) => api(path, { signal }), [path, revision], { enabled: active, keep: false });
  const records = list.data?.records || [];
  return <div className="form-stack">
    <LoadState loading={list.loading} error={list.error} retry={list.reload}>기록을 불러오는 중입니다.</LoadState>
    {list.data && !records.length && <p className="empty">저장된 결과가 없습니다.</p>}
    {records.length > 0 && <ul className="rows stage-version-list" aria-label="저장된 결과 목록">
      {records.map((record) => (
        <li key={`${record.kind}-${record.record_id}`}>
          <button className="btn btn-quiet work-list-link" type="button" disabled={disabled}
            aria-current={record.record_id === selected?.record_id && record.kind === selected?.kind ? "true" : undefined}
            onClick={() => onSelect(record)}>
            <strong>{record.label}</strong>
            <span className="small faint">{record.kind === "preview" ? "미리보기" : record.kind === "work"
              ? `단계별 작업 · ${STAGE_SETTING_LABELS[record.step]}` : record.kind === "version"
                ? "저장한 버전" : "공유 결과"} · {fmtTime(record.created_at)}</span>
          </button>
        </li>
      ))}
    </ul>}
    {(offset > 0 || list.data?.has_more) && <div className="actions">
      <Button className="btn btn-sm" disabled={list.loading || !offset} onClick={() => setOffset(offset - PAGE_SIZE)}>이전 기록</Button>
      <Button className="btn btn-sm" disabled={list.loading || !list.data?.has_more} onClick={() => setOffset(offset + PAGE_SIZE)}>다음 기록</Button>
    </div>}
  </div>;
}

function InlineResult({ stage, selection, active }) {
  const [position, setPosition] = useState({ page: null, offset: 0 });
  const title = useRef(null);
  const compact = useCompactLayout();
  const path = resultPath(stage, selection, { ...position, limit: stage === "pdf" ? 1 : WORK_PAGE_SIZE });
  const result = useAsync((signal) => api(path, { signal }), [path], { enabled: active, keep: false });
  useEffect(() => {
    if (active && compact && title.current) {
      title.current.focus({ preventScroll: true });
      title.current.scrollIntoView({ block: "nearest" });
    }
  }, [active, compact]);
  return <section className="form-stack stage-version-result" aria-label="저장된 결과">
    <h3 ref={title} tabIndex={-1}>저장된 결과</h3>
    <LoadState loading={result.loading} error={result.error} retry={result.reload}>결과를 불러오는 중입니다.</LoadState>
    {result.data && <>
      <VersionDetails response={result.data} selection={selection} />
      <HistoryResult stage={stage} response={result.data} offset={position.offset}
        turn={(page, offset) => setPosition({ page, offset })} />
    </>}
  </section>;
}

export function LabVersions({ stage, active }) {
  const { view, params } = useRoute();
  const id = view === stage ? params.get("version") : null;
  const kind = params.get("kind") || "preview";
  const headingId = useId();
  const title = stage === "retrieval" ? "이전 검색" : `${STAGE_LABEL[stage]} 버전`;
  const selection = id ? { kind, record_id: id } : null;
  return <section className="block stage-version-panel" aria-labelledby={headingId}>
    <h2 id={headingId}>{title}</h2>
    <div className={selection ? "stage-version-columns" : undefined}>
      <VersionList stage={stage} active={active} selected={selection}
        onSelect={(record) => openLabVersion(stage, record.record_id, record.kind)} />
      {selection && <InlineResult key={`${kind}-${id}`} stage={stage} selection={selection} active={active} />}
    </div>
  </section>;
}

export function VersionSource({ stage, active, selected, onSelect, alwaysOpen = false, children }) {
  const [expanded, expand] = useState(false);
  const [candidate, setCandidate] = useState(null);
  const panelId = useId();
  const open = alwaysOpen || expanded;
  const [select, { busy, error }] = useAction(async (record) => {
    setCandidate(record);
    const response = await api(resultPath(stage, record, { limit: 1 }));
    const settings = response.settings || {};
    const levels = (settings.chunking?.levels || response.result?.config?.levels || []).map((level) => level.name);
    const indexes = (settings.indexes || []).filter((index) => index.embedder).map((index) => index.name);
    onSelect({ ...record, stage, levels, indexes });
    expand(false);
  });
  return <div className="form-stack stage-version-picker">
    {alwaysOpen ? <h3>{children}</h3> : <div className="actions">
      <Button aria-expanded={open} aria-controls={panelId} onClick={() => expand(!expanded)}>{children}</Button>
      {selected && <span className="small faint" data-tip={selected.record_id}>{selected.label}</span>}
    </div>}
    <div id={panelId} hidden={!open}>
      {open && <VersionList key={stage} stage={stage} active={active} reusablePdf={stage === "pdf"}
        selected={selected} onSelect={select} disabled={busy} />}
    </div>
    <LoadState loading={busy} error={error} retry={() => select(candidate)}>버전을 확인하는 중입니다.</LoadState>
  </div>;
}
