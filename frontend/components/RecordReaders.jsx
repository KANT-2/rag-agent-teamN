import { useEffect, useState } from "react";
import { useReplayContent } from "../lib/hooks.js";
import { setRouteParams } from "../lib/router.js";
import { Field, Select } from "./form.jsx";
import { Modal } from "./Modal.jsx";
import { DocumentText } from "./ResultData.jsx";
import { SettingsInspector } from "./SettingsInspector.jsx";
import { ReaderHeading, ReaderToolbar, SourceReader } from "./SourceReader.jsx";
import { Button, Empty, LoadState, Panel, SectionHeading } from "./ui.jsx";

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
