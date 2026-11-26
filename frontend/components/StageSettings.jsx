import { useSuggestedName } from "../lib/suggest-name.js";
import { Combobox, Field, TextInput } from "./form.jsx";
import { createContext, useContext, useState } from "react";
import { api } from "../lib/api.js";
import { useAction } from "../lib/hooks.js";
import { STAGE_SETTING_LABELS } from "../lib/labels.js";
import { operators, stageSettings } from "../lib/resources.js";
import { stageSettingSummary } from "../lib/stage-settings.js";
import { Modal } from "./Modal.jsx";
import { useToast } from "./feedback.jsx";
import { Button, Status } from "./ui.jsx";

/** save({ stage, config, onSaved }) 로 저장 대화상자를 연다. 저장하면 목록을 다시 받고 onSaved(저장한 설정) 를 부른다. */
const StageSettingsContext = createContext(() => {});
export const useSaveStageSetting = () => useContext(StageSettingsContext);

export function StageSettingsProvider({ children }) {
  const [draft, setDraft] = useState(null);
  return <StageSettingsContext.Provider value={setDraft}>
    {children}
    {draft && <SaveDialog {...draft} onClose={() => setDraft(null)} />}
  </StageSettingsContext.Provider>;
}

function SaveDialog({ stage, config, onSaved, onClose }) {
  const { data: catalog } = operators.use();
  const { data: saved = [] } = stageSettings.use();
  const [name, setName] = useSuggestedName([STAGE_SETTING_LABELS[stage], stageSettingSummary(stage, config, catalog)], saved.map(item => item.name));
  const toast = useToast();
  const [save, { busy, error }] = useAction(async (name) => {
    const saved = await api("/stage-settings", { method: "POST", body: { stage, config, name } });
    await stageSettings.reload();
    onSaved?.(saved);
    toast("설정을 저장했어요.");
    onClose();
  });
  return <Modal id="stage-save-panel" open onClose={onClose} size="sm" title={`${STAGE_SETTING_LABELS[stage]} 설정 저장`}
    initialFocus="input" as="form" bodyProps={{ id: "stage-save-form", onSubmit: (event) => {
      event.preventDefault();
      const name = new FormData(event.currentTarget).get("name").trim();
      if (name) save(name);
    } }} footer={<Button id="stage-save-submit" form="stage-save-form" type="submit" className="btn btn-primary" busy={busy}>저장</Button>}>
    <div className="form-stack">
      <p id="stage-save-summary" className="small faint">{stageSettingSummary(stage, config, catalog)}</p>
      <Field label="설정 이름"><TextInput id="stage-save-name" name="name" required maxLength={120} value={name} onChange={event => setName(event.target.value)} /></Field>
      <Status id="stage-save-status" error={error} />
    </div>
  </Modal>;
}

export function SettingPicker(props) {
  return <Combobox {...props} placeholder="설정 이름 검색" />;
}
