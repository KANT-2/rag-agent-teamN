import { useSaveStageSetting } from "../../components/StageSettings.jsx";

export function LabHeader({ title }) {
  return <header className="page-head">
    <h1 tabIndex={-1}>{title}</h1>
  </header>;
}

export function SaveSettingButton({ stage, config, disabled = false, className = "btn", children }) {
  const save = useSaveStageSetting();
  return <button type="button" className={className} data-save-stage={stage} disabled={!config || disabled}
    onClick={() => save({ stage, config })}>{children}</button>;
}

export function DocumentSelect({ id, files, value, onChange, placeholder }) {
  return <label>문서<select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
    {(placeholder || !files.length) && <option value="" disabled={Boolean(files.length)}>{placeholder || "PDF 없음"}</option>}
    {files.map((file) => <option key={file} value={file}>{file}</option>)}
  </select></label>;
}
