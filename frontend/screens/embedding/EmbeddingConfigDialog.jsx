import { useSuggestedName, useTakenAliases } from "../../lib/suggest-name.js";
import { OptionExamples } from "../../components/OptionExamples.jsx";
import { StageIntro } from "../../components/Glossary.jsx";
import { Field, FieldGrid, FieldNote, Select, TextInput } from "../../components/form.jsx";
import { useEffect, useId, useMemo, useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { ParamForm } from "../../components/pipeline/ParamForm.jsx";
import { LoadState, Status } from "../../components/ui.jsx";
import { api, useWorkingOpenAIKey, useSession } from "../../lib/api.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { LAB_STAGE_LABELS } from "../../lib/labels.js";
import { newStep, operatorIndex } from "../../lib/pipeline.js";
import { operators } from "../../lib/resources.js";
import { CreateDialogFooter, useMatches, VersionPicker, versionSummary } from "../labs/CreateDialog.jsx";
import { SaveSettingButton } from "../labs/LabControls.jsx";

function sourceKey(source) {
  return source && `${source.kind}:${source.record_id}`;
}

const METHOD_FILTER = { name: "method", label: "청킹 방식", options: (data) => data?.methods };

function LocalModel({ options, value, onChange }) {
  const listId = useId();
  return <Field label="모델"><TextInput list={listId} value={value} autoComplete="off" spellCheck={false}
    onChange={(event) => onChange(event.target.value)} />
    <datalist id={listId}>{options.map((name) => <option key={name} value={name} />)}</datalist>
  </Field>;
}

export function EmbeddingConfigDialog({ initial, onClose, onQueued, onOpenVersion }) {
  const { data: catalog, loading: catalogLoading, error: catalogError } = operators.use();
  const ops = useMemo(() => operatorIndex(catalog), [catalog]);
  const providers = ops.forSlot("embed");
  const apiKey = useWorkingOpenAIKey();
  const session = useSession();
  const [purpose,setPurpose]=useState(initial.purpose || "");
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
  const [originalEmbed,setOriginalEmbed]=useState(initial.embed || null);
  useEffect(()=>{if(!originalEmbed && embed?.op)setOriginalEmbed(embed);},[originalEmbed,embed]);
  const schema = ops.info("embed", provider)?.schema;
  const localModels = Object.keys(schema?.["x-embedding-dimensions"] || {});
  const { model: localModelProperty, ...otherProperties } = schema?.properties || {};
  const local = provider === "sentence_transformers";
  const levels = (chunkVersion?.chunking?.levels || []).map((item) => item.name);
  if (level && !levels.includes(level)) levels.push(level);
  const modelAvailable = Boolean(String(embed?.params.model ?? schema?.properties?.model?.default ?? "").trim());
  const hasCredential = provider !== "openai" || apiKey || session.server_openai;
  const body = source && { source: { kind: source.kind, record_id: source.record_id }, level: level || null, embed };
  const matches = useMatches("/data/versions/embedding", body, source && embed && modelAvailable && !inputError);

  const takenAliases = useTakenAliases("embedding");
  const [alias, setAlias] = useSuggestedName([source?.filename || "검색용 변환", draft?.params?.model || draft?.op], takenAliases);
  const [start, job] = useAction(async () => {
    await api("/data/versions/embedding", { method: "POST", sendKey: true, body: { ...body, alias, purpose } });
    onQueued();
  });
  const canStart = Boolean(source && embed && modelAvailable && hasCredential && matches.data && !inputError);

  function changeParams(params) {
    setInputError(null);
    setDraft({ ...embed, params });
  }

  return <Modal open onClose={onClose} title="검색용 변환, 색인" as="form" id="new-embedding"
    bodyProps={{ id: "embedding-config-form", onSubmit: (event) => {
      event.preventDefault();
      if (canStart) start();
    } }}
    footer={<CreateDialogFooter formId="embedding-config-form" onClose={onClose} existing={matches.data?.selected}
      onOpen={onOpenVersion} startLabel="검색용 변환, 색인 실행" rerunLabel="검색용 변환, 색인 다시 실행" busy={job.busy} disabled={!canStart}>
      <SaveSettingButton stage="embed" config={embed} disabled={Boolean(inputError) || !modelAvailable}>임베딩 설정 저장</SaveSettingButton>
    </CreateDialogFooter>}>
    <div className="settings-example-layout"><div className="settings-controls">
    <StageIntro name="embed" />
    <Field label="이번에 확인하고 싶은 것 (선택)"><TextInput value={purpose} onChange={event=>setPurpose(event.target.value)} maxLength={2000} placeholder="예: 조각을 키우면 앞뒤 설명을 함께 찾을까요?"/></Field>
    <Field label="별칭"><TextInput value={alias} onChange={(event) => setAlias(event.target.value)} maxLength={120} placeholder="겹치지 않는 이름을 미리 채워 뒀어요" /></Field>
    <div className="form-stack">
      <VersionPicker stage="chunking" label="청킹" legend="입력 청킹 버전" placeholder="문서명, 청킹 방식 또는 버전"
        filter={METHOD_FILTER} name="embedding-chunk-source" selected={chunkVersion}
        onSelect={(record) => { setSource(record); setLevel(""); }}
        describe={(record) => ({
          title: record.filename || (record.kind === "index" ? LAB_STAGE_LABELS.index : "청킹 버전"),
          summary: versionSummary(record, record.method,
            record.chunk_count != null && `청크 ${record.chunk_count.toLocaleString("ko")}개`),
        })} />
      <FieldGrid>
        <Field label="청킹 계층"><Select value={level} disabled={!source} onChange={(event) => setLevel(event.target.value)}>
          <option value="">기본 계층</option>
          {levels.map((name) => <option key={name} value={name}>{name}</option>)}
        </Select></Field>
        <Field label="임베딩 공급자"><Select value={provider || ""} onChange={(event) => {
          setInputError(null);
          setDraft(newStep(ops, "embed", event.target.value));
        }}>
          {providers.map((item) => <option key={item.name} value={item.name}>{item.label}</option>)}
        </Select></Field>
        {local && localModelProperty && <LocalModel options={localModels} value={embed.params.model ?? localModelProperty.default}
          onChange={(model) => changeParams({ ...embed.params, model })} />}
      </FieldGrid>
      {embed && <ParamForm key={embed.op} schema={local ? { ...schema, properties: otherProperties } : schema}
        params={embed.params} modelKind={provider === "openai" ? "embedding" : null}
        onChange={changeParams} onError={(message) => setInputError(new Error(message))} />}
      {!hasCredential && <FieldNote>OpenAI API 키가 필요해요.</FieldNote>}
      <LoadState loading={retrySource.loading} error={retrySource.error} retry={retrySource.reload}>
        선택한 청킹 버전의 설정을 불러오는 중이에요.
      </LoadState>
      <LoadState loading={catalogLoading} error={catalogError} retry={operators.reload}>임베딩 모델 설정을 불러오는 중이에요.</LoadState>
      <Status error={inputError || job.error} />
      <LoadState loading={matches.loading} error={matches.error} retry={matches.reload}>
        같은 설정으로 저장된 임베딩을 확인하는 중이에요.
      </LoadState>
      {matches.data?.selected && <section aria-label="같은 설정으로 저장된 임베딩">
        <h3>같은 설정으로 저장된 임베딩</h3>
        <ul className="rows version-metadata">{matches.data.records.map((record) => <li key={record.record_id}>
          <button type="button" className="link-btn" onClick={() => onOpenVersion(record)}>
            {record.filename || source.filename}  준비한 결과 보기
          </button>
        </li>)}</ul>
      </section>}
    </div>
    </div>
    <OptionExamples stage="embed" current={originalEmbed || embed} changed={embed} source={source && {kind:source.kind,record_id:source.record_id}} sourceStage="chunking" />
    </div>
  </Modal>;
}
