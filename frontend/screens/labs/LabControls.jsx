import { useSaveStageSetting } from "../../components/StageSettings.jsx";
import { openLabHistory } from "./LabHistory.jsx";

export function LabHeader({ stage, title }) {
  return <header className="page-head">
    <h1 tabIndex={-1}>{title}</h1>
    <button type="button" className="btn" data-lab-history={stage} aria-haspopup="dialog" onClick={() => openLabHistory(stage)}>이전 실행</button>
  </header>;
}

export function SaveSettingButton({ stage, config, disabled = false, className = "btn", children }) {
  const save = useSaveStageSetting();
  return <button type="button" className={className} data-save-stage={stage} disabled={!config || disabled}
    onClick={() => save({ stage, config })}>{children}</button>;
}

export function DocumentSelect({ id, files, value, onChange }) {
  return <label>문서<select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
    {!files.length && <option value="">PDF 없음</option>}
    {files.map((file) => <option key={file} value={file}>{file}</option>)}
  </select></label>;
}
