import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button, LoadState } from "../../components/ui.jsx";
import { api, qs } from "../../lib/api.js";
import { fmtMs, fmtRatio, fmtTime } from "../../lib/format.js";
import { useAsync, useCompactLayout } from "../../lib/hooks.js";
import { useOperatorLabels } from "../../lib/resources.js";
import { navigate } from "../../lib/router.js";
import { STAGE_SETTING_LABELS, stageSettingSummary } from "../../lib/stage-settings.js";
import { ChunkPage, ParsedPage, RankedHits, SimilarityTable, WorkResultBody } from "../workbench/WorkResults.jsx";
import { workPath, WORK_PAGE_SIZE } from "../workbench/work-api.js";
const HISTORY_SIZE = 12;
const LAB_TITLES = { pdf: "PDF 분석", chunking: "청킹", embedding: "임베딩", retrieval: "검색" };

export function openLabHistory(stage, recordId = null, kind = "preview", onSelect = null, reusablePdf = false) {
  window.dispatchEvent(new CustomEvent("lab-history-open", { detail: { stage, recordId, kind, onSelect, reusablePdf } }));
}

function useHistoryData(path) {
  return useAsync((signal) => api(path, { signal }), [path], { enabled: Boolean(path), keep: false });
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

function HistoryResult({ stage, response, offset, turn, close }) {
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
    const source = historySource(page.source_file, { image, goTo: archived ? jump : (next) => {
      close();
      navigate("pdf", { doc: page.source_file, page: next });
    } });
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
        <Button key={parent.record_id} className="btn btn-sm" data-tip={parent.record_id}
          onClick={() => openLabHistory(parent.stage, parent.record_id, parent.kind)}>
          {LAB_TITLES[parent.stage]} 버전 · {parent.record_id}
        </Button>
      ))}
    </div>}
    {Object.keys(settings).length > 0 && <details><summary>실행 설정</summary>
      <pre className="code-box">{JSON.stringify(settings, null, 2)}</pre>
    </details>}
  </div>;
}

function HistoryContent({ stage, recordId, kind, onSelect, reusablePdf, close }) {
  const compact = useCompactLayout();
  const [listOffset, setListOffset] = useState(0);
  const [selection, select] = useState(recordId ? { kind, record_id: recordId } : null);
  const [position, setPosition] = useState({ page: null, offset: 0 });
  const [reveal, setReveal] = useState(false);
  const resultTitle = useRef(null);
  const list = useHistoryData(`/labs/history/${stage}${qs({ offset: listOffset, limit: HISTORY_SIZE, reusable_pdf: reusablePdf })}`);
  const result = useHistoryData(selection && `/labs/history/${stage}/result${qs({
    kind: selection.kind, record_id: selection.record_id, pdf_page: position.page, offset: position.offset,
    limit: stage === "pdf" ? 1 : WORK_PAGE_SIZE,
  })}`);
  const records = list.data?.records || [];
  const versionTitle = { pdf: "PDF 파싱", chunking: "청킹", embedding: "임베딩" }[stage];
  function chooseVersion() {
    const response = result.data;
    const settings = response.settings || {};
    const levels = (settings.chunking?.levels || response.result?.config?.levels || []).map((level) => level.name);
    const indexes = (settings.indexes || []).filter((index) => index.embedder).map((index) => index.name);
    onSelect({ ...selection, stage, levels, indexes });
    close();
  }
  useEffect(() => {
    if (reveal && result.data && compact) {
      resultTitle.current.focus({ preventScroll: true });
      resultTitle.current.scrollIntoView({ block: "nearest" });
      setReveal(false);
    }
  }, [reveal, result.data, compact]);

  return (
    <>
      <header className="modal-head">
        <h2 id="lab-history-title">{versionTitle ? `${versionTitle} 버전 목록` : "검색 이전 실행"}</h2>
        <button id="lab-history-close" type="button" className="btn btn-quiet btn-sm" aria-label="닫기" onClick={close}>×</button>
      </header>
      <div className="modal-body lab-history-body">
        <section className="form-stack" aria-label="실행 기록 목록">
          <LoadState loading={list.loading} error={list.error} retry={list.reload}>기록을 불러오는 중입니다.</LoadState>
          {list.data && !records.length && <p className="empty">저장된 결과가 없습니다.</p>}
          <ul id="lab-history-list" className="rows">{records.map((record) => (
            <li key={`${record.kind}-${record.record_id}`}>
              <button className="btn btn-quiet work-list-link" type="button"
                aria-current={record.record_id === selection?.record_id ? "true" : undefined}
                onClick={() => { select(record); setPosition({ page: null, offset: 0 }); setReveal(true); }}>
                <strong>{record.label}</strong>
                <span className="small faint">{record.kind === "preview" ? "미리보기" : record.kind === "work"
                  ? `단계별 작업 · ${STAGE_SETTING_LABELS[record.step]}` : record.kind === "version"
                    ? "저장한 버전" : "공유 결과"} · {fmtTime(record.created_at)}</span>
              </button>
            </li>
          ))}</ul>
          <div id="lab-history-pages" className="actions" hidden={!listOffset && !list.data?.has_more}>
            <button id="lab-history-prev" type="button" className="btn btn-sm" disabled={!listOffset}
              onClick={() => setListOffset(listOffset - HISTORY_SIZE)}>이전 기록</button>
            <button id="lab-history-next" type="button" className="btn btn-sm" disabled={!list.data?.has_more}
              onClick={() => setListOffset(listOffset + HISTORY_SIZE)}>다음 기록</button>
          </div>
        </section>
        <section id="lab-history-content" className="form-stack" aria-labelledby="lab-history-result-title">
          <h3 id="lab-history-result-title" ref={resultTitle} tabIndex={-1}>실행 결과</h3>
          <LoadState loading={result.loading} error={result.error} retry={result.reload}>결과를 불러오는 중입니다.</LoadState>
          <div id="lab-history-result" className="form-stack" aria-busy={result.loading || undefined}>
            {!selection && <p className="empty">목록에서 실행을 고르세요.</p>}
            {result.data && <>
              <VersionDetails response={result.data} selection={selection} />
              {onSelect && <div><Button className="btn btn-primary" onClick={chooseVersion}>이 버전 사용</Button></div>}
              <HistoryResult key={selection.record_id} stage={stage} response={result.data} offset={position.offset}
                turn={(page, offset) => setPosition({ page, offset })} close={close} />
            </>}
          </div>
        </section>
      </div>
    </>
  );
}

export function LabHistory() {
  const ref = useRef(null);
  const [current, setCurrent] = useState(null);
  useLayoutEffect(() => {
    const open = ({ detail }) => setCurrent((old) => ({ ...detail, version: (old?.version || 0) + 1 }));
    window.addEventListener("lab-history-open", open);
    return () => window.removeEventListener("lab-history-open", open);
  }, []);
  useLayoutEffect(() => {
    if (!current) return;
    if (!ref.current.open) ref.current.showModal();
    ref.current.querySelector("#lab-history-close")?.focus();
  }, [current]);
  return (
    <dialog id="lab-history" className="modal modal-lg" aria-labelledby="lab-history-title" ref={ref}
      onClose={() => setCurrent(null)} onClick={(event) => {
        if (event.target === event.currentTarget) event.currentTarget.close();
      }}>
      {current && <HistoryContent key={current.version} {...current} close={() => ref.current.close()} />}
    </dialog>
  );
}
