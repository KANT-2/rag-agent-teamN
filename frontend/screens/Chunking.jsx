import { useState } from "react";
import { PipelineEditor, PresetSelect } from "../components/pipeline/PipelineEditor.jsx";
import { Button, KvList, Row, Status } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { useAction } from "../lib/hooks.js";
import { operatorIndex, partSummary } from "../lib/pipeline.js";
import { defaultConfig, documents, operators } from "../lib/resources.js";
import { navigate, parseHash } from "../lib/router.js";
import { selectedChunks } from "./labs/embedding-selection.js";
import { DocumentSelect, LabHeader, SaveSettingButton } from "./labs/LabControls.jsx";
import { LabVersions, openLabVersion, refreshLabVersions, VersionSource } from "./labs/LabVersions.jsx";
import { saveDataVersion } from "./labs/version-api.js";

const TONES = ["s1", "s2", "s3", "s4"];

function ChunkResults({ output, add }) {
  const { data: result, filename, pipeline } = output;
  const all = result.levels.flatMap((level) => result.by_level[level] || []);
  const byId = new Map(all.map((item) => [item.chunk_id, item]));
  const longest = Math.max(1, ...all.map((item) => item.text.length));
  const span = Math.max(1, result.page_end - result.page_start);
  const stats = result.levels.flatMap((level) => {
    const item = result.level_stats[level] || {};
    return [[`${level} 청크 수`, item.count ?? 0], [`${level} 평균 글자`, item.chars_avg ?? "-"],
      item.with_parent && [`${level} 부모 있음`, `${item.with_parent}/${item.count}`],
      item.children_avg && [`${level} 자식 평균`, item.children_avg]];
  });
  return <div id="chunk-result" className="two-col">
    <section className="block">
      <div className="block-head"><h2>페이지 원문</h2></div>
      <KvList rows={stats} />
      <pre id="chunk-page-text" className="code-box tall">{result.page_text || "(이 페이지에 추출된 텍스트가 없습니다.)"}</pre>
    </section>
    <section className="block">
      <div className="block-head"><h2>청크</h2><span className="small faint">
        {result.levels.map((level) => `${level} ${result.by_level[level]?.length || 0}`).join(" · ")}
      </span></div>
      {all.length > 0 && result.page_start != null && <div id="chunk-lanes" className="chunk-lanes" aria-label="쪽 안의 청크 위치">
        {result.levels.map((level, levelIndex) => <div key={level} className="lane">
          <span className="lane-label mono">{level}</span>
          <div className="lane-track">{(result.by_level[level] || []).map((chunk, i) => {
            const start = Math.max(chunk.char_start, result.page_start);
            const end = Math.min(chunk.char_end, result.page_end);
            return <button key={chunk.chunk_id} type="button" className={`lane-seg ${TONES[levelIndex % TONES.length]}${i % 2 ? " alt" : ""}`}
              style={{ left: `${(start - result.page_start) / span * 100}%`, width: `${Math.max(0.6, (end - start) / span * 100)}%` }}
              aria-label={`${level} 청크 ${i + 1}로 이동`} data-tip={`${level} ${i + 1} · ${chunk.text.length}자`}
              onClick={() => document.getElementById(`chunk-row-${level}-${i}`)?.scrollIntoView({ block: "nearest" })} />;
          })}</div>
        </div>)}
      </div>}
      <div id="chunk-list">{result.levels.map((level, i) => {
        const items = result.by_level[level] || [];
        return <section key={level} className="chunk-level">
          <h3 className="sub-label"><span className={`swatch ${TONES[i % TONES.length]}`} />계층 {level} · {items.length}개</h3>
          <ul className="rows">{items.map((chunk, index) => {
            const parent = byId.get(chunk.parent_id);
            const tooLong = Array.from(chunk.text).length > 4000;
            return <Row key={chunk.chunk_id} id={`chunk-row-${level}-${index}`} rank={index + 1}
              title={chunk.section_title || `청크 ${index + 1}`} tip={chunk.chunk_id}
              aside={<span className="tag">{chunk.text.length}자 · {chunk.token_count} tok</span>}
              meta={[`p.${chunk.pdf_pages?.join(", ")}`, chunk.parent_id && `부모 ${parent ? `${parent.section_title || ""} (${parent.text.length}자)` : "다른 쪽"}`,
                chunk.child_ids?.length > 0 && `자식 ${chunk.child_ids.length}개`, chunk.method].filter(Boolean).join(" · ")}
              bar={{ pct: chunk.text.length / longest * 100, tip: `${chunk.text.length}자` }} body={chunk.text}>
              <Button className="btn btn-sm chunk-embed-action" disabled={tooLong}
                onClick={() => add(chunk, `${filename} · PDF ${chunk.pdf_pages?.join(", ")}쪽 · ${level} ${index + 1}`, pipeline, result.history_id)}>
                {tooLong ? "임베딩 입력 한도 초과 (4,000자)" : "이 청크를 임베딩에 추가"}
              </Button>
            </Row>;
          })}</ul>
        </section>;
      })}</div>
    </section>
  </div>;
}

export function Chunking({ active }) {
  const { data: files = [], error: docsError } = documents.use();
  const { data: base, error: configError } = defaultConfig.use();
  const { data: catalog, error: opsError } = operators.use();
  const ops = operatorIndex(catalog);
  const [selection, select] = useState("");
  const [parse, setParse] = useState(null);
  const [draft, setDraft] = useState(null);
  const [selectionError, setSelectionError] = useState(null);
  const [expanded, setExpanded] = useState(false);
  const [parseVersion, setParseVersion] = useState(null);
  const filename = selection || files[0] || "";
  const config = draft || base;
  const parser = parse || base?.parse?.op || "pymupdf";
  const [run, { result, error, busy }] = useAction(async (page) => {
    setSelectionError(null);
    const resolved = await api("/config/resolve", { method: "POST", body: { config, scope: "chunking" } });
    if (!resolved.ok) {
      setExpanded(true);
      throw new Error(resolved.errors.join(" · "));
    }
    const pipeline = { parse: { op: parser, params: {} }, chunking: resolved.config.chunking };
    const data = await api("/labs/chunking", { method: "POST", body: { filename, page, ...pipeline } });
    refreshLabVersions("chunking");
    return { data, filename, pipeline: { parse: data.parse || pipeline.parse, chunking: data.chunking || pipeline.chunking } };
  });
  const [saveVersion, saved] = useAction(async () => {
    const version = await saveDataVersion("chunking", { source: parseVersion, chunking: config.chunking });
    refreshLabVersions("chunking");
    if (parseHash().view === "chunking") openLabVersion("chunking", version.record_id, version.kind);
  });
  function add(chunk, label, pipeline, recordId) {
    const prior = selectedChunks.get();
    const rest = prior.filter((item) => item.chunk.chunk_id !== chunk.chunk_id);
    if (rest.length >= 32) { setSelectionError(new Error("청크는 32개까지 비교할 수 있습니다.")); return; }
    selectedChunks.set([...rest, { chunk, label, text: chunk.text, pipeline,
      source: recordId ? { kind: "preview", record_id: recordId } : null,
      setup: JSON.stringify({ ...pipeline, level: chunk.level }) }]);
    navigate("embedding");
  }
  return <section id="view-chunking" className="view-section">
    <LabHeader title="청킹" />
    <LabVersions stage="chunking" active={active} />
    <section id="lab-chunking" className="lab-pane">
      <div className="form-stack">
        <VersionSource stage="pdf" active={active} selected={parseVersion} onSelect={setParseVersion}>파싱 버전 선택</VersionSource>
        <div className="actions">
          <Button busy={saved.busy} disabled={!parseVersion || !config} onClick={saveVersion}>청킹 버전 저장</Button>
        </div>
      </div>
      <form id="chunk-form" className="inline-form toolbar keep" onSubmit={(e) => {
        e.preventDefault();
        run(Number(new FormData(e.currentTarget).get("page")));
      }}>
        <DocumentSelect id="chunk-doc-select" files={files} value={filename} onChange={select} />
        <label className="narrow">PDF 쪽<input id="chunk-page" name="page" type="number" min="1" defaultValue="1" required /></label>
        <label>파서<select id="chunk-parser" value={parser} onChange={(e) => setParse(e.target.value)}>
          {ops.forSlot("parse").map((op) => <option key={op.name} value={op.name}>{op.label}</option>)}
        </select></label>
        {base && <label>구조 프리셋<PresetSelect base={base} onPick={(preset) => setDraft({ ...config, chunking: preset.config.chunking })} /></label>}
        <Button type="submit" className="btn btn-primary" busy={busy} disabled={!config || !filename || !catalog}>이 페이지 나누기</Button>
        <SaveSettingButton stage="chunking" config={config?.chunking}>청킹 설정 저장</SaveSettingButton>
      </form>
      <details id="chunk-cfg-details" className="options chunk-cfg" open={expanded} onToggle={(e) => setExpanded(e.currentTarget.open)}>
        <summary id="chunk-cfg-summary">청킹 계층 설정{config && ` · ${partSummary(ops, "chunking", config)}`}</summary>
        {config && <PipelineEditor value={config} onChange={setDraft} parts={["chunking"]} scope="chunking" open={["chunking"]} />}
      </details>
      <Status id="chunk-status" error={saved.error || error || selectionError || docsError || configError || opsError}
        loading={busy || saved.busy}>{(busy || saved.busy) && "나누는 중…"}</Status>
      {result && <ChunkResults output={result} add={add} />}
    </section>
  </section>;
}
