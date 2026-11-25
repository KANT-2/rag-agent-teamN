import { useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { Field, TextInput } from "../../components/form.jsx";
import { Button, Status } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { useAction } from "../../lib/hooks.js";
import { navigate } from "../../lib/router.js";


export function LocalImportDialog({ close }) {
  const [bundle, setBundle] = useState(null);
  const [fileError, setFileError] = useState(null);
  const [register, state] = useAction(async () => {
    const result = await api("/experiment-imports", { method: "POST", body: bundle });
    close();
    if (result.works[0]) navigate(`/rag-work?work=${encodeURIComponent(result.works[0])}`);
    else if (result.experiments[0]) navigate(`/experiments?exp=${encodeURIComponent(result.experiments[0])}`);
  });
  return <Modal open onClose={close} title="로컬 결과 등록" as="form"
    bodyProps={{ onSubmit: (event) => { event.preventDefault(); if (bundle) register(); } }}
    footer={<><Button onClick={close}>취소</Button><Button className="btn btn-primary" onClick={register} disabled={!bundle} busy={state.busy}>공용 Lab에 등록</Button></>}>
    <div className="form-stack">
      <p>로컬 Lab에서 내보낸 결과 파일을 선택하세요. 설정·저장 결과·벡터·Trace를 현재 로그인 계정의 기록으로 등록합니다.</p>
      <pre>python -m scripts.export_lab_result --work-id 작업ID --output result.lab.json</pre>
      <p className="small faint">실험 ID는 --experiment-id로 지정합니다. 공용 Lab에 동일한 원본 PDF가 있어야 합니다.</p>
      <Field label="결과 파일"><TextInput type="file" accept=".json,application/json" required onChange={async (event) => {
        setBundle(null); setFileError(null);
        try {
          const file = event.target.files[0];
          if (!file) return;
          if (file.size > 100 * 1024 * 1024) throw new Error("100MB 이하의 파일을 선택하세요.");
          const data = JSON.parse(await file.text());
          if (data.schema_version !== "rag-lab-result-v1") throw new Error("Lab 내보내기 파일을 선택하세요.");
          setBundle(data);
        } catch (error) { setFileError(error); }
      }} /></Field>
      {bundle && <p className="note">로컬 작업 {bundle.roots?.works?.length || 0}개 · 실험 {bundle.roots?.experiments?.length || 0}개 · 내보낸 시각 {bundle.exported_at}</p>}
      <Status error={fileError || state.error} />
    </div>
  </Modal>;
}
