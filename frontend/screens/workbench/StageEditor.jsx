import { Field, FieldNote, Select } from "../../components/form.jsx";
import { useState } from "react";
import { ParamForm } from "../../components/pipeline/ParamForm.jsx";
import { PipelineEditor } from "../../components/pipeline/PipelineEditor.jsx";
import { newStep, openaiModelKind, operatorIndex, schemaDefaults } from "../../lib/pipeline.js";
import { displayName } from "../../lib/format.js";

export function StageEditor({ stage, workflow, catalog, value, onChange, onError }) {
  const [manualPrompt, setManualPrompt] = useState(null);
  if (stage.kind === "chunking" || stage.kind === "list") {
    const wrap = (input) => stage.kind === "list" ? { steps: input } : input;
    const config = { ...workflow.config, [stage.key]: stage.kind === "list" ? value.steps : value };
    return <PipelineEditor value={config} parts={[stage.key]} open={[stage.key]} validate={false}
      onChange={(next) => onChange(wrap(next[stage.key]))} />;
  }
  if (stage.kind === "fields") return <ParamForm schema={stage.schema} params={value} onChange={onChange} onError={onError} />;

  const ops = operatorIndex(catalog);
  const wrapped = stage.kind === "optional" || stage.kind === "fusion";
  const step = wrapped ? value.step : manualPrompt || value;
  const info = step && ops.info(stage.slot, step.op);
  const schema = info ? structuredClone(info.schema) : null;
  if (stage.slot === "retrieve" && schema?.properties) delete schema.properties.index;
  const choices = ops.forSlot(stage.slot).filter((op) => !stage.choices?.length || stage.choices.includes(op.name));
  const update = (next) => onChange(wrapped ? { ...value, step: next } : next);
  const promptSchema = step?.op === "manual_qa" ? ops.info("prompt", "custom")?.schema : null;
  const prompt = promptSchema && schemaDefaults(promptSchema);
  const version = prompt && schema.properties.version;
  if (prompt) prompt.system = version["x-prompt-text"]?.[step.params?.version || version.default] || "";
  const editStep = (params) => {
    setManualPrompt(null);
    update({ ...step, params });
  };
  const editPrompt = (params) => {
    const unchanged = params.system === prompt.system && params.user_template === prompt.user_template;
    setManualPrompt(unchanged ? null : step);
    update(unchanged ? step : { op: "custom", params });
  };
  return <>
    <Field label={({parse:'읽기 방식',embed:'변환 방식',dense:'검색 방식',bm25:'검색 방식',fusion:'결합 방식',rerank:'재정렬 방식',context:'근거 구성 방식',prompt:'지시문 방식',generation:'답변 생성 방식'})[stage.key] || '처리 방식'}><Select value={step?.op || ""} onChange={(event) => {
        const next = event.target.value ? newStep(ops, stage.slot, event.target.value) : null;
        if (stage.key === "generation" && next?.op === "mock") next.params.model = "mock";
        setManualPrompt(null);
        update(next);
      }}>
        {stage.kind === "optional" && <option value="">사용 안 함</option>}
        {choices.map(({ name, label }) => <option key={name} value={name}>{displayName(label)}</option>)}
      </Select>
    </Field>
    {info?.description && <FieldNote className="pe-desc">{info.description}</FieldNote>}
    {schema && <ParamForm key={step.op} schema={schema} params={step.params || {}} onError={onError}
      modelKind={openaiModelKind(stage.slot, step.op)} onChange={editStep} />}
    {prompt && <ParamForm schema={promptSchema} params={manualPrompt ? value.params : prompt} onError={onError}
      onChange={editPrompt} />}
    {stage.kind === "fusion" && <ParamForm schema={stage.schema} params={value}
      onChange={onChange} onError={onError} />}
  </>;
}
