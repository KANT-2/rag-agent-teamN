import { buildPipelineEditor, opInfo, openaiModelKind, opsFor, paramForm, schemaDefaults } from "./pipeline.js";
import { h } from "./browser.js";

function mountStageEditor(target, stage, catalog, value) {
  let read;
  const config = structuredClone(value);
  const changed = () => {};
  const custom = (schema, values, modelKind) => paramForm(schema, values, {}, changed, modelKind);
  const render = () => {
    if (stage.kind === "chunking" || stage.kind === "list") {
      const input = structuredClone(catalog.config);
      input[stage.key] = stage.kind === "list" ? config.steps : config;
      const editor = buildPipelineEditor(target, { parts: [stage.key], open: [stage.key], validateOnChange: false });
      editor.set(input, { resolve: false });
      read = () => {
        const selected = editor.get()[stage.key];
        return stage.kind === "list" ? { steps: selected } : selected;
      };
      return;
    }
    read = () => structuredClone(config);
    if (stage.kind === "fields") {
      target.replaceChildren(custom(stage.schema, config));
      return;
    }

    const wrapped = stage.kind === "optional" || stage.kind === "fusion";
    const step = wrapped ? config.step : config;
    const choices = opsFor(stage.slot).filter((op) => !stage.choices.length || stage.choices.includes(op.name));
    const select = h("select", {},
      stage.kind === "optional" ? h("option", { value: "", text: "사용 안 함" }) : null,
      ...choices.map((op) => h("option", { value: op.name, text: op.label })));
    select.value = step?.op || "";
    select.addEventListener("change", () => {
      const info = opInfo(stage.slot, select.value);
      const selected = info ? { op: info.name, params: schemaDefaults(info.schema) } : null;
      if (stage.key === "generation" && selected?.op === "mock") selected.params.model = "mock";
      if (wrapped) config.step = selected;
      else Object.assign(config, selected);
      render();
      target.querySelector("select").focus();
    });
    const info = step && opInfo(stage.slot, step.op);
    const schema = info ? structuredClone(info.schema) : null;
    if (stage.slot === "retrieve" && schema?.properties) delete schema.properties.index;
    if (stage.key === "prompt" && step.op === "manual_qa") {
      const editableSchema = opInfo("prompt", "custom").schema;
      const initial = schemaDefaults(editableSchema);
      const version = schema.properties.version;
      initial.system = version["x-prompt-text"][step.params?.version || version.default];
      const draft = { ...initial };
      read = () => draft.system === initial.system && draft.user_template === initial.user_template
        ? structuredClone(config) : { op: "custom", params: { ...draft } };
      target.replaceChildren(h("label", { class: "field" }, "기법", select),
        paramForm(schema, step.params ||= {}, {}, render), custom(editableSchema, draft));
      return;
    }
    target.replaceChildren(h("label", { class: "field" }, "기법", select),
      ...(info?.description ? [h("p", { class: "field-note pe-desc", text: info.description })] : []),
      ...(schema ? [custom(schema, step.params ||= {}, openaiModelKind(stage.slot, step.op))].filter(Boolean) : []),
      ...(stage.kind === "fusion" ? [custom(stage.schema, config)] : []));
  };
  render();
  return () => read();
}

export { mountStageEditor };
