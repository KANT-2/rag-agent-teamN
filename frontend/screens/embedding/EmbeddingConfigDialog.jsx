import { useId, useMemo, useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { ParamForm } from "../../components/pipeline/ParamForm.jsx";
import { Button, Empty, LoadState, Status } from "../../components/ui.jsx";
import { api, useWorkingOpenAIKey, useSession } from "../../lib/api.js";
import { fmtTime } from "../../lib/format.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { newStep, operatorIndex } from "../../lib/pipeline.js";
import { operators } from "../../lib/resources.js";
import { SaveSettingButton } from "../labs/LabControls.jsx";
import { CatalogFilter, CatalogPager, useCatalogPaging } from "../labs/VersionCatalog.jsx";

function sourceKey(source) {
  return source && `${source.kind}:${source.record_id}`;
}

function ChunkPicker({ source, onSelect }) {
  const paging = useCatalogPaging(6);
  const { query, offset, size } = paging;
  const [method, setMethod] = useState("");
  const list = useAsync((signal) => api("/data/versions/chunking", { signal, query: {
    status: "done", search: query, method, offset, limit: size,
  } }), [query, method, offset]);
  const records = list.data?.records || [];

  return <fieldset className="form-stack chunk-source-picker">
    <legend>입력 청킹 버전</legend>
    <div className="inline-form version-catalog-filters" role="search" aria-label="입력 청킹 버전 검색">
      <label className="inline-label version-catalog-search">청킹 버전 검색
        <input type="search" value={paging.search} maxLength={240} placeholder="문서명, 청킹 방식 또는 버전"
          onKeyDown={(event) => { if (event.key === "Enter" && !event.nativeEvent.isComposing) event.preventDefault(); }}
          onChange={(event) => paging.setSearch(event.target.value)} />
      </label>
      <CatalogFilter label="청킹 방식" value={method} options={list.data?.methods || []} onChange={(value) => {
        setMethod(value);
        paging.setOffset(0);
      }} />
    </div>
    {source && <p className="small version-picker-selection">선택한 청킹 버전 · {source.filename && `${source.filename} · `}
      <code>{source.version || source.record_id}</code></p>}
    <LoadState loading={list.loading} error={list.error} retry={list.reload}>완료된 청킹 버전을 불러오는 중입니다.</LoadState>
    {list.data && !list.loading && !list.error && !records.length && <Empty>선택할 청킹 버전이 없습니다.</Empty>}
    {!list.loading && records.length > 0 && <ul className="rows version-picker-options">
      {records.map((record) => <li key={sourceKey(record)}>
        <label className="chunk-source-option">
          <input type="radio" name="embedding-chunk-source" checked={sourceKey(record) === sourceKey(source)}
            onChange={() => onSelect(record)} />
          <span><strong>{record.filename || (record.kind === "index" ? "공유 인덱스" : "청킹 버전")}</strong>
            <code>{record.version || record.record_id}</code>
            <span className="small faint">{[record.method, record.chunk_count != null && `청크 ${record.chunk_count.toLocaleString("ko")}개`,
              record.created_at && fmtTime(record.created_at)].filter(Boolean).join(" · ")}</span>
          </span>
        </label>
      </li>)}
    </ul>}
    <CatalogPager offset={offset} size={size} total={list.data?.total || 0} busy={list.loading}
      onPage={paging.setOffset} label="청킹 버전 선택 페이지" />
  </fieldset>;
}

function LocalModel({ options, value, onChange }) {
  const listId = useId();
  return <label>모델<input list={listId} value={value} autoComplete="off" spellCheck={false}
    onChange={(event) => onChange(event.target.value)} />
    <datalist id={listId}>{options.map((name) => <option key={name} value={name} />)}</datalist>
  </label>;
}

export function EmbeddingConfigDialog({ initial, onClose, onQueued, onOpenVersion }) {
  const { data: catalog, loading: catalogLoading, error: catalogError } = operators.use();
  const ops = useMemo(() => operatorIndex(catalog), [catalog]);
  const providers = ops.forSlot("embed");
  const apiKey = useWorkingOpenAIKey();
  const session = useSession();
  const [source, setSource] = useState(() => initial.source ? { ...initial.source, filename: initial.filename } : null);
  const [level, setLevel] = useState(initial.level || "");
  const [draft, setDraft] = useState(initial.embed || null);
  const [inputError, setInputError] = useState(null);
  const retrying = Boolean(source && initial.source && sourceKey(source) === sourceKey(initial.source) && !source.chunking);
  const retrySource = useAsync((signal) => api("/data/versions/chunking", { signal, query: {
    status: "done", search: source.record_id, limit: 6,
  } }), [source?.record_id], { enabled: retrying, keep: false });
  const chunkVersion = retrySource.data?.records.find((record) => sourceKey(record) === sourceKey(source)) || source;

  const provider = ops.info("embed", draft?.op)?.name || ops.info("embed", "sentence_transformers")?.name || providers[0]?.name;
  const embed = useMemo(() => (draft?.op === provider ? draft : newStep(ops, "embed", provider)), [draft, ops, provider]);
  const schema = ops.info("embed", provider)?.schema;
  const localModels = Object.keys(schema?.["x-embedding-dimensions"] || {});
  const { model: localModelProperty, ...otherProperties } = schema?.properties || {};
  const local = provider === "sentence_transformers";
  const levels = (chunkVersion?.chunking?.levels || []).map((item) => item.name);
  if (level && !levels.includes(level)) levels.push(level);
  const modelAvailable = Boolean(String(embed?.params.model ?? schema?.properties?.model?.default ?? "").trim());
  const hasCredential = provider !== "openai" || apiKey || session.server_openai;
  const matches = useAsync(async (signal) => {
    await new Promise((resolve) => setTimeout(resolve, 180));
    signal.throwIfAborted();
    return api("/data/versions/embedding/matches", { method: "POST", body: {
      source: { kind: source.kind, record_id: source.record_id }, level: level || null, embed,
    }, signal });
  }, [source, level, embed], { enabled: Boolean(source && embed && modelAvailable && !inputError), keep: false });

  const [start, job] = useAction(async () => {
    await api("/data/versions/embedding", { method: "POST", sendKey: true, body: {
      source: { kind: source.kind, record_id: source.record_id }, level: level || null, embed,
    } });
    onQueued();
  });
  const canStart = Boolean(source && embed && modelAvailable && hasCredential && matches.data && !inputError);

  function changeParams(params) {
    setInputError(null);
    setDraft({ ...embed, params });
  }

  return <Modal open onClose={onClose} title="새 임베딩" as="form" id="new-embedding"
    bodyProps={{ id: "embedding-config-form", onSubmit: (event) => {
      event.preventDefault();
      if (canStart) start();
    } }}
    footer={<>
      <Button className="btn btn-quiet" onClick={onClose}>취소</Button>
      <SaveSettingButton stage="embed" config={embed} disabled={Boolean(inputError) || !modelAvailable}>임베딩 설정 저장</SaveSettingButton>
      {matches.data?.selected && <Button onClick={() => onOpenVersion(matches.data.selected)}>기존 버전 열기</Button>}
      <Button type="submit" form="embedding-config-form" className="btn btn-primary" busy={job.busy} disabled={!canStart}>
        {matches.data?.selected ? "다시 임베딩" : "임베딩 시작"}
      </Button>
    </>}>
    <div className="form-stack">
      <ChunkPicker source={chunkVersion} onSelect={(record) => { setSource(record); setLevel(""); }} />
      <div className="field-grid">
        <label>청킹 계층<select value={level} disabled={!source} onChange={(event) => setLevel(event.target.value)}>
          <option value="">기본 계층</option>
          {levels.map((name) => <option key={name} value={name}>{name}</option>)}
        </select></label>
        <label>임베딩 공급자<select value={provider || ""} onChange={(event) => {
          setInputError(null);
          setDraft(newStep(ops, "embed", event.target.value));
        }}>
          {providers.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}
        </select></label>
        {local && localModelProperty && <LocalModel options={localModels} value={embed.params.model ?? localModelProperty.default}
          onChange={(model) => changeParams({ ...embed.params, model })} />}
      </div>
      {embed && <ParamForm key={embed.op} schema={local ? { ...schema, properties: otherProperties } : schema}
        params={embed.params} modelKind={provider === "openai" ? "embedding" : null}
        onChange={changeParams} onError={(message) => setInputError(new Error(message))} />}
      {!hasCredential && <p className="field-note">OpenAI API 키가 필요합니다.</p>}
      <LoadState loading={retrySource.loading} error={retrySource.error} retry={retrySource.reload}>
        선택한 청킹 버전의 설정을 불러오는 중입니다.
      </LoadState>
      <LoadState loading={catalogLoading} error={catalogError} retry={operators.reload}>임베딩 모델 설정을 불러오는 중입니다.</LoadState>
      <Status error={inputError || job.error} />
      <LoadState loading={matches.loading} error={matches.error} retry={matches.reload}>
        같은 설정으로 저장된 임베딩을 확인하는 중입니다.
      </LoadState>
      {matches.data?.selected && <section aria-label="같은 설정으로 저장된 임베딩">
        <h3>같은 설정으로 저장된 임베딩</h3>
        <ul className="rows version-metadata">{matches.data.records.map((record) => <li key={record.record_id}>
          <button type="button" className="link-btn" onClick={() => onOpenVersion(record)}>
            {record.filename || source.filename} · {record.version}
          </button>
        </li>)}</ul>
      </section>}
    </div>
  </Modal>;
}
