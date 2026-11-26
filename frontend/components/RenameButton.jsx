import { useId, useState } from "react";
import { api } from "../lib/api.js";
import { useAction } from "../lib/hooks.js";
import { Modal } from "./Modal.jsx";
import { Field, TextInput } from "./form.jsx";
import { Button, Status } from "./ui.jsx";

export function RenameButton({ label, name, path, maxLength, onSaved, body }) {
  const formId = useId();
  const [edit, setEdit] = useState(null);
  const [save, saving] = useAction(async () => {
    await api(path, { method: "PUT", body: body ? body(edit.draft.trim()) : { name: edit.draft.trim(), previous_name: edit.original } });
    setEdit(null);
    onSaved();
  });
  const close = () => { if (!saving.busy) setEdit(null); };
  const valid = Boolean(edit?.draft.trim()) && edit.draft.trim() !== edit.original;
  return <>
    <Button className="btn btn-sm" aria-label={`${label} 이름 변경`} onClick={() => {
      saving.reset();
      setEdit({ original: name, draft: name });
    }}>이름 변경</Button>
    <Modal open={Boolean(edit)} onClose={close} title={`${label} 이름 변경`} size="sm"
      initialFocus="input" as="form" bodyProps={{ id: formId, onSubmit: event => {
        event.preventDefault();
        if (valid) save();
      } }} footer={<div className="actions">
        <Button className="btn" onClick={close} disabled={saving.busy}>취소</Button>
        <button className="btn btn-primary" type="submit" form={formId} disabled={!valid || saving.busy}>
          {saving.busy ? "저장 중" : "저장"}
        </button>
      </div>}>
      <Field label={`${label} 이름`}><TextInput name="name" value={edit?.draft ?? ""} required maxLength={maxLength}
        onChange={event => setEdit({ ...edit, draft: event.target.value })} disabled={saving.busy} /></Field>
      <Status error={saving.error} />
    </Modal>
  </>;
}
