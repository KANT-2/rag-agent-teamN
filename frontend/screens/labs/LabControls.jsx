import { Field, Select } from "../../components/form.jsx";
import { useSaveStageSetting } from "../../components/StageSettings.jsx";

export function SaveSettingButton({ stage, config, disabled = false, className = "btn", children }) {
  const save = useSaveStageSetting();
  return <button type="button" className={className} disabled={!config || disabled}
    onClick={() => save({ stage, config })}>{children}</button>;
}

export function DocumentSelect({ id, files, value, onChange, placeholder }) {
  return <Field label="문서"><Select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
    {(placeholder || !files.length) && <option value="" disabled={Boolean(files.length)}>{placeholder || "PDF 없음"}</option>}
    {files.map((file) => <option key={file} value={file}>{file}</option>)}
  </Select></Field>;
}
