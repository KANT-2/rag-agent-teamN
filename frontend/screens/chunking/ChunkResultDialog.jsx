import { CopyText } from "../../components/CopyText.jsx";
import { VersionStory } from '../../components/VersionStory.jsx';
import { Field, Select } from "../../components/form.jsx";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { Empty, LoadState } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { useAsync } from "../../lib/hooks.js";
import { useOperatorLabels } from "../../lib/resources.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { VersionLink } from "../labs/LabVersions.jsx";
import { CatalogPager } from "../labs/VersionCatalog.jsx";

const PAGE_SIZE = 12;

function splitSource(text, bounds) {
  if (!bounds) return null;
  const { start, end } = bounds;
  let point = 0;
  let offset = 0;
  let startOffset = 0;
  // The saved offsets count Python code points. JavaScript slice counts UTF-16 units.
  for (const character of text) {
    if (point === start) startOffset = offset;
    if (point === end) break;
    point += 1;
    offset += character.length;
  }
  return point === end ? [text.slice(0, startOffset), text.slice(startOffset, offset), text.slice(offset)] : null;
}

function ChunkSourceText({ text, bounds }) {
  const pane = useRef(null);
  const highlight = useRef(null);
  const split = useMemo(() => splitSource(text || "", bounds), [text, bounds]);

  useLayoutEffect(() => {
    if (!split) return;
    const target = highlight.current.getClientRects()[0];
    if (target) pane.current.scrollTop += target.top - pane.current.getBoundingClientRect().top - pane.current.clientHeight / 3;
  }, [split]);

  return <section className="form-stack" aria-label="입력 파싱 텍스트">
    <h3>입력 파싱 텍스트</h3>
    {typeof text === "string" ? <pre className="code-box work-preview-text chunk-source-text" ref={pane} tabIndex={0}>
      {split ? <>{split[0]}<mark ref={highlight}>{split[1]}</mark>{split[2]}</> : text || "(추출된 텍스트 없음)"}
    </pre> : <Empty>저장된 입력 파싱 텍스트가 없어요.</Empty>}
  </section>;
}

function readChunkResult(signal, selection, filename, offset, includeText) {
  const { kind, record_id } = selection;
  return api("/data/versions/chunking/result", {
    signal, query: { kind, record_id, filename, offset, limit: PAGE_SIZE, include_text: includeText },
  });
}

function ChunkDocument({ selection, filename, onDocument }) {
  const { label, catalog } = useOperatorLabels();
  const [offset, setOffset] = useState(0);
  const [active, setActive] = useState(null);
  const { kind, record_id: id } = selection;
  const first = useAsync((signal) => readChunkResult(signal, selection, filename, 0, true), [kind, id, filename], { keep: false });
  const next = useAsync((signal) => readChunkResult(signal, selection, filename, offset, false), [kind, id, filename, offset],
    { enabled: offset > 0 && Boolean(first.data), keep: false });
  const response = first.data;
  const current = offset ? next : first;
  const rows = current.data?.rows || [];
  const settings = response?.settings;
  const sourceStart = response?.source_start || 0;
  const sourceEnd = response?.source_end ?? Infinity;
  const sourceAvailable = typeof response?.source_text === "string";

  return <>
    <LoadState loading={first.loading} error={first.error} retry={first.reload}>저장된 조각 나누기 결과를 불러오는 중이에요.</LoadState>
    {response && <>
      <div className="actions small version-metadata">
        {response.documents?.length > 1 ? <Field label="문서"><Select value={response.filename} onChange={(event) => onDocument(event.target.value)}>
          {response.documents.map((name) => <option key={name} value={name}>{name}</option>)}
        </Select></Field> : <strong>{response.filename || selection.filename}</strong>}
        {settings?.parse?.op && <span>파서  {label("parse", settings.parse.op)}</span>}
      </div>
      {response.parents?.length > 0 && <div className="actions">
        {response.parents.map((parent) => <VersionLink key={`${parent.kind}-${parent.record_id}`} record={parent} label="입력 파싱 버전" />)}
      </div>}
      {settings?.chunking && <p className="small faint result-settings">청킹 설정  {stageSettingSummary("chunking", settings.chunking, catalog)} <CopyText text={() => ({ version: response.version || selection.version || id, chunking: settings.chunking })} label="설정 복사" /></p>}
      <div className="work-preview-columns chunk-comparison">
        <ChunkSourceText text={response.source_text} bounds={active} />
        <section className="form-stack" aria-label="조각 목록">
          <div className="block-head"><h3>조각 목록</h3><span className="small faint">{response.total}개</span></div>
          {offset > 0 && <LoadState loading={next.loading} error={next.error} retry={next.reload}>청크를 불러오는 중이에요.</LoadState>}
          {!current.loading && !current.error && !rows.length && <Empty>저장된 청크가 없어요.</Empty>}
          {rows.length > 0 && <ol className="rows chunk-comparison-rows" start={offset + 1}>
            {rows.map((chunk, index) => {
              const start = Math.max(0, chunk.char_start - sourceStart);
              const end = Math.min(chunk.char_end, sourceEnd) - sourceStart;
              const canLocate = sourceAvailable && Number.isSafeInteger(chunk.char_start) && Number.isSafeInteger(chunk.char_end) && end > start;
              const title = `${offset + index + 1}. ${chunk.section_title || "청크"}`;
              const Row = canLocate ? "button" : "div";
              const controls = canLocate ? { type: "button", "aria-pressed": active?.id === chunk.chunk_id,
                onClick: () => setActive({ id: chunk.chunk_id, start, end }) } : {};
              return <li key={chunk.chunk_id}>
                <Row className="chunk-row-select" {...controls}>
                  <strong>{title}</strong>
                  <span className="small faint">{chunk.level}{chunk.pdf_pages?.length ? `  PDF ${chunk.pdf_pages.join(", ")}쪽` : ""}</span>
                  <span className="chunk-row-text">{chunk.table?.header && !chunk.text.includes(chunk.table.header)
                    ? chunk.table.header + "\n" : ""}{chunk.text}</span>
                </Row>
              </li>;
            })}
          </ol>}
          <CatalogPager offset={offset} size={PAGE_SIZE} total={response.total} busy={current.loading} label="조각 목록 페이지"
            onPage={(page) => { setOffset(page); setActive(null); }} />
        </section>
      </div>
    </>}
  </>;
}

export function ChunkResultDialog({ selection, filename, onDocument, onClose }) {
  return <Modal open title="조각 나누기 결과" subtitle={selection.filename || "같은 문서가 어디에서 나뉘었는지 확인해요"} onClose={onClose}>
    <VersionStory stage="chunking" record={{...selection,kind:selection.kind,record_id:selection.record_id}}/>
    <ChunkDocument key={filename || ""} selection={selection} filename={filename} onDocument={onDocument} />
  </Modal>;
}
