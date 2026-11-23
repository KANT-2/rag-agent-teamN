import { useEffect, useMemo, useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { PipelineEditor } from "../../components/pipeline/PipelineEditor.jsx";
import { Button, Empty, LoadState, Status } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { fmtTime } from "../../lib/format.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { defaultConfig, operators } from "../../lib/resources.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { SaveSettingButton } from "../labs/LabControls.jsx";
import { CatalogPager, useCatalogPaging } from "../labs/VersionCatalog.jsx";

function ParseVersionPicker({ selected, onSelect }) {
  const paging = useCatalogPaging(6);
  const [parser, setParser] = useState("");
  const { query, offset, size } = paging;
  const list = useAsync((signal) => api("/data/versions/pdf", { signal, query: {
    status: "done", reusable: true, search: query, parser, offset, limit: size,
  } }), [query, parser, offset]);
  const records = list.data?.records || [];

  return <fieldset className="form-stack chunk-source-picker">
    <legend>입력 파싱 버전</legend>
    <div className="inline-form version-catalog-filters" role="search" aria-label="입력 파싱 버전 검색">
      <label className="inline-label version-catalog-search">파싱 버전 검색
        <input type="search" placeholder="문서명, 파서 또는 버전" maxLength={240} value={paging.search}
          onKeyDown={(event) => { if (event.key === "Enter" && !event.nativeEvent.isComposing) event.preventDefault(); }}
          onChange={(event) => paging.setSearch(event.target.value)} />
      </label>
      <label className="inline-label">파서<select value={parser} onChange={(event) => {
        setParser(event.target.value);
        paging.setOffset(0);
      }}>
        <option value="">전체</option>
        {(list.data?.parsers || []).map((item) => <option value={item.name} key={item.name}>{item.label}</option>)}
      </select></label>
    </div>
    {selected && <p className="small version-picker-selection">선택한 파싱 버전 · {selected.filename} · <code>{selected.version || selected.record_id}</code></p>}
    <LoadState loading={list.loading} error={list.error} retry={list.reload}>완료된 파싱 버전을 불러오는 중입니다.</LoadState>
    {list.data && !list.loading && !list.error && !records.length && <Empty>선택할 파싱 버전이 없습니다.</Empty>}
    {!list.loading && records.length > 0 && <ul className="rows version-picker-options">
      {records.map((record) => <li key={`${record.kind}-${record.record_id}-${record.filename}`}>
        <label className="chunk-source-option">
          <input type="radio" name="chunk-source" checked={record.kind === selected?.kind && record.record_id === selected?.record_id
            && record.filename === selected?.filename}
            onChange={() => onSelect(record)} />
          <span><strong>{record.filename}</strong><code>{record.version}</code>
            <span className="small faint">{[record.parser_label, record.page_count != null && `${record.page_count}쪽`,
              record.created_at && fmtTime(record.created_at)].filter(Boolean).join(" · ")}</span></span>
        </label>
      </li>)}
    </ul>}
    <CatalogPager offset={offset} size={size} total={list.data?.total || 0} busy={list.loading} onPage={paging.setOffset}
      label="파싱 버전 선택 페이지" />
  </fieldset>;
}

export function ChunkSetupDialog({ initial, onClose, onQueued, onOpenVersion }) {
  const base = defaultConfig.use();
  const catalog = operators.use();
  const [source, setSource] = useState(() => initial.source && !(initial.documents?.length > 1) && {
    ...initial.source, filename: initial.source.filename || initial.filename, version: initial.parse_version,
  });
  const [mode, setMode] = useState(initial.chunking ? "direct" : "preset");
  const [presetKey, setPresetKey] = useState("");
  const [draft, setDraft] = useState(null);
  const editing = mode === "direct";
  const presetList = useAsync((signal) => api("/config/presets", { method: "POST", body: { config: base.data }, signal }),
    [base.data], { enabled: !editing && Boolean(base.data) });
  const savedList = useAsync((signal) => api("/stage-settings", { signal }), [], { enabled: !editing });

  useEffect(() => {
    if (editing) return undefined;
    const refresh = (event) => { if (event.detail?.stage === "chunking") savedList.reload(); };
    document.addEventListener("stage-setting-saved", refresh);
    return () => document.removeEventListener("stage-setting-saved", refresh);
  }, [editing, savedList.reload]);

  const builtins = (presetList.data || []).map((item) => ({ id: `preset-${item.id}`, label: item.label, chunking: item.config.chunking }));
  const saved = (savedList.data?.settings || []).filter((item) => item.stage === "chunking")
    .map((item) => ({ id: `saved-${item.setting_id}`, label: item.name, chunking: item.config }));
  const preset = [...builtins, ...saved].find((item) => item.id === presetKey);
  const config = useMemo(() => draft || (initial.chunking && base.data ? { ...base.data, chunking: initial.chunking } : base.data),
    [draft, initial.chunking, base.data]);
  const chunking = editing ? config?.chunking : preset?.chunking;
  const sourceRef = source && { kind: source.kind, record_id: source.record_id };
  if (source?.kind === "work" && source.filename) sourceRef.filename = source.filename;
  const matches = useAsync(async (signal) => {
    await new Promise((resolve) => setTimeout(resolve, 220));
    signal.throwIfAborted();
    return api("/data/versions/chunking/matches", { method: "POST", body: { source: sourceRef, chunking }, signal });
  }, [source, chunking], { enabled: Boolean(source && chunking), keep: false });
  const existing = matches.data?.selected;
  const [enqueue, job] = useAction(async () => {
    await api("/data/versions/chunking", { method: "POST", body: { source: sourceRef, chunking } });
    onQueued();
  });

  return <Modal open title="새 청킹" onClose={onClose} as="form"
    bodyProps={{ id: "chunk-setup", onSubmit: (event) => {
      event.preventDefault();
      const invalid = event.currentTarget.querySelector('[aria-invalid="true"]');
      if (invalid) invalid.focus();
      else if (matches.data) enqueue();
    } }} footer={<>
      <Button className="btn btn-quiet" onClick={onClose}>취소</Button>
      {editing && <SaveSettingButton stage="chunking" config={chunking}>청킹 설정 저장</SaveSettingButton>}
      {existing && <Button onClick={() => onOpenVersion(existing)}>기존 버전 열기</Button>}
      <Button type="submit" form="chunk-setup" className="btn btn-primary" disabled={!matches.data} busy={job.busy}>
        {existing ? "다시 청킹" : "청킹 시작"}
      </Button>
    </>}>
    <ParseVersionPicker selected={source} onSelect={setSource} />
    <fieldset className="form-stack chunk-setup-method">
      <legend>청킹 설정</legend>
      <div className="actions">
        <label className="checkbox-label"><input type="radio" name="chunk-mode" checked={!editing}
          onChange={() => setMode("preset")} />프리셋 적용</label>
        <label className="checkbox-label"><input type="radio" name="chunk-mode" checked={editing}
          onChange={() => setMode("direct")} />직접 설정</label>
      </div>
      <LoadState loading={base.loading} error={base.error} retry={defaultConfig.reload}>기본 설정을 불러오는 중입니다.</LoadState>
      {editing ? <>
        <LoadState loading={catalog.loading} error={catalog.error} retry={operators.reload}>청킹 설정 항목을 불러오는 중입니다.</LoadState>
        {config && catalog.data && <PipelineEditor value={config} onChange={setDraft} parts={["chunking"]} scope="chunking" />}
      </> : <>
        <LoadState loading={presetList.loading} error={presetList.error} retry={presetList.reload}>기본 프리셋을 불러오는 중입니다.</LoadState>
        <LoadState loading={savedList.loading} error={savedList.error} retry={savedList.reload}>저장한 프리셋을 불러오는 중입니다.</LoadState>
        <div className="field"><label htmlFor="chunk-setup-preset">청킹 프리셋</label>
          <select id="chunk-setup-preset" value={presetKey} onChange={(event) => setPresetKey(event.target.value)}>
            <option value="">프리셋을 선택하세요</option>
            {[{ label: "기본 프리셋", items: builtins }, { label: "저장한 청킹 설정", items: saved }].map(({ label, items }) => items.length > 0 &&
              <optgroup label={label} key={label}>{items.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}</optgroup>)}
          </select>
        </div>
        {preset && <p className="small faint">{stageSettingSummary("chunking", preset.chunking, catalog.data)}</p>}
      </>}
    </fieldset>
    <LoadState loading={matches.loading} error={matches.error} retry={matches.reload}>같은 입력과 설정의 청킹 버전을 확인하는 중입니다.</LoadState>
    {existing && <p className="note version-metadata">같은 파싱 버전과 설정으로 저장한 청킹 결과가 있습니다. <code>{existing.version || existing.record_id}</code></p>}
    <Status error={job.error} />
  </Modal>;
}
