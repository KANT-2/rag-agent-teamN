import { createContext, useContext, useEffect, useId, useRef, useState } from "react";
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
  const toast = useToast();
  const [save, { busy, error }] = useAction(async (name) => {
    const saved = await api("/stage-settings", { method: "POST", body: { stage, config, name } });
    await stageSettings.reload();
    onSaved?.(saved);
    toast("설정을 저장했습니다.");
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
      <label className="field">설정 이름<input id="stage-save-name" name="name" required maxLength={120} /></label>
      <Status id="stage-save-status" error={error} />
    </div>
  </Modal>;
}

export function SettingPicker({ id, label, choices, value, onChange }) {
  const uid = useId();
  const listId = `${id || uid}-options`;
  const [query, setQuery] = useState(null);
  const [active, setActive] = useState(-1);
  const list = useRef(null);
  const selected = choices.find((item) => item.value === value) || choices[0];
  const filter = query?.trim().normalize().toLocaleLowerCase("ko");
  const matches = choices.filter((item) => !filter || item.name.normalize().toLocaleLowerCase("ko").includes(filter));
  const open = query !== null;
  const close = () => { setQuery(null); setActive(-1); };
  const start = () => { setQuery(""); setActive(Math.max(0, choices.indexOf(selected))); };
  const choose = (item) => { if (item) onChange(item.value); close(); };

  useEffect(() => {
    if (open && active >= 0) list.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  return <div className="field comparison-setting-picker"><div className="comparison-setting-input">
    {id && <input id={id} type="hidden" value={selected?.value ?? ""} />}
    <input id={id ? `${id}-search` : undefined} type="text" role="combobox" aria-label={label} aria-controls={listId}
      aria-expanded={open} aria-activedescendant={open && matches[active] ? `${listId}-${active}` : undefined}
      aria-autocomplete="list" placeholder="설정 이름 검색" autoComplete="off" spellCheck={false}
      value={query ?? selected?.name ?? ""} onFocus={start} onClick={() => { if (!open) start(); }} onBlur={close}
      onChange={(event) => { setQuery(event.target.value); setActive(0); }} onKeyDown={(event) => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === "Escape" && open) { event.stopPropagation(); close(); }
        if (event.key === "Enter" && open) { event.preventDefault(); choose(matches[active]); }
        if (["ArrowDown", "ArrowUp"].includes(event.key)) {
          event.preventDefault();
          if (!open) start();
          else setActive(Math.min(matches.length - 1, Math.max(0, active + (event.key === "ArrowDown" ? 1 : -1))));
        }
      }} />
    <ul id={listId} ref={list} className="combo-list comparison-setting-options" role="listbox" aria-label={label} hidden={!open}>
      {matches.map((item, index) => <li key={item.value} id={`${listId}-${index}`} role="option"
        aria-selected={item.value === selected?.value} className={`combo-opt${index === active ? " combo-active" : ""}`}
        title={item.summary} onMouseDown={(event) => event.preventDefault()} onClick={() => choose(item)}>{item.name}</li>)}
      {!matches.length && <li className="combo-empty" role="presentation">검색 결과가 없습니다.</li>}
    </ul>
  </div></div>;
}
