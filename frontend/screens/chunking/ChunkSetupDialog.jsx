import { useSuggestedName, useTakenAliases } from "../../lib/suggest-name.js";
import { OptionExamples } from "../../components/OptionExamples.jsx";
import { StageIntro } from "../../components/Glossary.jsx";
import { Field, FieldSet, Radio, RadioGroup, Select, TextInput } from "../../components/form.jsx";
import { useMemo, useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { PipelineEditor } from "../../components/pipeline/PipelineEditor.jsx";
import { LoadState, Status } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { useAction } from "../../lib/hooks.js";
import { defaultConfig, operators, presets, stageSettings } from "../../lib/resources.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { InvalidFieldsContext, useInvalidFields } from "../../lib/validity.js";
import { SaveSettingButton } from "../labs/LabControls.jsx";
import { CreateDialogFooter, useMatches, VersionPicker, versionSummary } from "../labs/CreateDialog.jsx";

const PARSER_FILTER = { name: "parser", label: "파서", options: (data) => data?.parsers };

export function ChunkSetupDialog({ initial, onClose, onQueued, onOpenVersion }) {
  const base = defaultConfig.use();
  const catalog = operators.use();
  const [purpose,setPurpose]=useState(initial.purpose || "");
  const [invalidField, reportInvalid] = useInvalidFields();
  const [source, setSource] = useState(() => initial.source && !(initial.documents?.length > 1) && {
    ...initial.source, filename: initial.source.filename || initial.filename, version: initial.parse_version,
  });
  const [mode, setMode] = useState(initial.chunking ? "direct" : "preset");
  const [presetKey, setPresetKey] = useState("team-default");
  const [draft, setDraft] = useState(null);
  const editing = mode === "direct";
  const presetList = presets.use();
  const savedList = stageSettings.use();

  const builtins = (presetList.data || []).map((item) => ({ id: `preset-${item.id}`, label: item.label, chunking: item.config.chunking }));
  const saved = (savedList.data || []).filter((item) => item.stage === "chunking")
    .map((item) => ({ id: `saved-${item.setting_id}`, label: item.name, chunking: item.config }));
  const preset = presetKey==='team-default'?{label:'팀 기본 프리셋',chunking:base.data?.chunking}:[...builtins, ...saved].find((item) => item.id === presetKey);
  const config = useMemo(() => draft || (initial.chunking && base.data ? { ...base.data, chunking: initial.chunking } : base.data),
    [draft, initial.chunking, base.data]);
  const chunking = editing ? config?.chunking : preset?.chunking;
  const sourceRef = source && { kind: source.kind, record_id: source.record_id };
  if (source?.kind === "work" && source.filename) sourceRef.filename = source.filename;
  const matches = useMatches("/data/versions/chunking", { source: sourceRef, chunking }, source && chunking);
  const existing = matches.data?.selected;
  const takenAliases = useTakenAliases("chunking");
  const [alias, setAlias] = useSuggestedName([source?.filename || "조각", mode==="preset" ? "팀 기본" : "직접 설정"], takenAliases);
  const [enqueue, job] = useAction(async () => {
    await api("/data/versions/chunking", { method: "POST", body: { source: sourceRef, chunking, alias, purpose } });
    onQueued();
  });

  return <Modal open title="조각 나누기" onClose={onClose} as="form"
    bodyProps={{ id: "chunk-setup", onSubmit: (event) => {
      event.preventDefault();
      if (invalidField) invalidField();
      else if (matches.data) enqueue();
    } }} footer={<CreateDialogFooter formId="chunk-setup" onClose={onClose} existing={existing} onOpen={onOpenVersion}
      startLabel="조각 나누기 실행" rerunLabel="조각 다시 나누기" busy={job.busy} disabled={!matches.data || Boolean(invalidField)}>
      {editing && <SaveSettingButton stage="chunking" config={chunking} disabled={Boolean(invalidField)}>청킹 설정 저장</SaveSettingButton>}
    </CreateDialogFooter>}>
    <div className="settings-example-layout"><div className="settings-controls">
    <StageIntro name="chunking" />
    <Field label="이번에 확인하고 싶은 것 (선택)"><TextInput value={purpose} onChange={event=>setPurpose(event.target.value)} maxLength={2000} placeholder="예: 조각을 키우면 앞뒤 설명을 함께 찾을까요?"/></Field>
    <Field label="별칭"><TextInput value={alias} onChange={(event) => setAlias(event.target.value)} maxLength={120} placeholder="겹치지 않는 이름을 미리 채워 뒀어요" /></Field>
    <VersionPicker stage="pdf" label="파싱" legend="입력 파싱 버전" placeholder="문서명, 파서 또는 버전"
      query={{ reusable: true }} filter={PARSER_FILTER} sameFile name="chunk-source" selected={source} onSelect={setSource}
      describe={(record) => ({ title: record.filename,
        summary: versionSummary(record, record.parser_label, record.page_count != null && `${record.page_count}쪽`) })} />
    <FieldSet legend="청킹 설정">
      <RadioGroup>
        <Radio name="chunk-mode" checked={!editing} onChange={() => setMode("preset")}>프리셋 적용</Radio>
        <Radio name="chunk-mode" checked={editing} onChange={() => setMode("direct")}>직접 설정</Radio>
      </RadioGroup>
      <LoadState loading={base.loading} error={base.error} retry={defaultConfig.reload}>기본 설정을 불러오는 중이에요.</LoadState>
      {editing ? <>
        <LoadState loading={catalog.loading} error={catalog.error} retry={operators.reload}>청킹 설정 항목을 불러오는 중이에요.</LoadState>
        {config && catalog.data && <InvalidFieldsContext.Provider value={reportInvalid}>
          <PipelineEditor value={config} onChange={setDraft} parts={["chunking"]} scope="chunking" />
        </InvalidFieldsContext.Provider>}
      </> : <>
        <LoadState loading={presetList.loading} error={presetList.error} retry={presets.reload}>기본 프리셋을 불러오는 중이에요.</LoadState>
        <LoadState loading={savedList.loading} error={savedList.error} retry={stageSettings.reload}>저장한 프리셋을 불러오는 중이에요.</LoadState>
        <Field label="청킹 프리셋" htmlFor="chunk-setup-preset">
          <Select id="chunk-setup-preset" value={presetKey} onChange={(event) => setPresetKey(event.target.value)}>
            <option value="team-default">팀 기본 프리셋 · 처음이면 그대로 써요</option>
            {[{ label: "기본 프리셋", items: builtins }, { label: "저장한 청킹 설정", items: saved }].map(({ label, items }) => items.length > 0 &&
              <optgroup label={label} key={label}>{items.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}</optgroup>)}
          </Select>
        </Field>
        {preset && <p className="small faint">{stageSettingSummary("chunking", preset.chunking, catalog.data)}</p>}
      </>}
    </FieldSet>
    <LoadState loading={matches.loading} error={matches.error} retry={matches.reload}>같은 입력과 설정의 청킹 버전을 확인하는 중이에요.</LoadState>
    {existing && <p className="note version-metadata">같은 파싱 버전과 설정으로 저장한 조각 나누기 결과가 있어요. 기존 결과 열기로 바로 확인해요.</p>}
    <Status error={job.error} />
    </div>
    <OptionExamples stage="chunking" current={initial.chunking || base.data?.chunking} changed={chunking} source={sourceRef} sourceStage="pdf" />
    </div>
  </Modal>;
}
