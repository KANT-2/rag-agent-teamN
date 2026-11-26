import { useSuggestedName, useTakenAliases } from "../lib/suggest-name.js";
import { Field, FieldNote, FieldSet, TextInput } from "../components/form.jsx";
import { useState } from "react";
import { Modal } from "../components/Modal.jsx";
import { Button, Status } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { useAction } from "../lib/hooks.js";
import { watchJob } from "../lib/jobs.js";
import { VersionPicker, versionSummary } from "./labs/CreateDialog.jsx";

const keyOf = (record) => `${record.kind}:${record.record_id}`;

export function SharedIndexDialog({ initial = [], onClose, onQueued = () => {} }) {
  const [selected, setSelected] = useState(initial);
  const takenAliases = useTakenAliases("embedding");
  const [alias, setAlias] = useSuggestedName(["공유 색인", selected.length ? `결과 ${selected.length}개` : ""], takenAliases);
  const [start, state] = useAction(async () => {
    const result = await api("/indexes/from-results", { method: "POST", body: {
      alias, sources: selected.map(({ kind, record_id }) => ({ kind, record_id })),
    } });
    watchJob(result.job_id);
    onQueued(result.job_id);
    onClose();
  });
  const toggle = (record) => setSelected((prior) => prior.some((item) => keyOf(item) === keyOf(record))
    ? prior.filter((item) => keyOf(item) !== keyOf(record)) : [...prior, record]);

  return <Modal id="new-shared-index" open title="공유 인덱스 만들기" onClose={onClose} as="form"
    bodyProps={{ id: "shared-index-form", onSubmit: (event) => {
      event.preventDefault();
      if (selected.length && !state.busy) start();
    } }}
    footer={<>
      <Button className="btn btn-quiet" onClick={onClose}>취소</Button>
      <Button className="btn btn-primary" type="submit" form="shared-index-form"
        busy={state.busy} disabled={!selected.length}>공유 인덱스 생성</Button>
    </>}>
    <p>선택한 문서의 파싱, 조각 나누기 결과와 저장된 벡터로 공유 인덱스를 만들어요.
      생성한 인덱스와 포함된 문서는 모든 사용자가 조회하고 검색할 수 있어요.</p>
    <FieldNote>먼저 PDF 분석 → 청킹 → 임베딩을 완료하세요. 여러 문서는 같은 청킹, 임베딩 설정으로 만든 결과를 선택하세요.
      선택한 벡터를 재사용하므로 임베딩을 다시 계산하지 않아요.</FieldNote>
    <Field label="별칭"><TextInput value={alias} maxLength={120}
      placeholder="예: 프린터 설명서 4종" onChange={(event) => setAlias(event.target.value)} /></Field>
    <FieldSet disabled={state.busy} legend="공유할 임베딩">
      <VersionPicker stage="embedding" path="/indexes/sources" label="임베딩" name="shared-index-source"
        placeholder="문서명, 모델 또는 버전" multiple selected={selected} onSelect={toggle}
        describe={(record) => ({ title: record.filename || "임베딩 버전",
          summary: versionSummary(record, record.model, `${record.vector_count ?? 0}개 벡터`) })} />
      {selected.length > 0 && <ul className="rows" aria-label="선택한 임베딩">
        {selected.map((record) => <li key={keyOf(record)} className="actions">
          <span>{record.alias || record.filename || record.record_id}</span>
          <Button className="btn btn-sm" onClick={() => toggle(record)}
            aria-label={`${record.alias || record.record_id} 선택 해제`}>선택 해제</Button>
        </li>)}
      </ul>}
    </FieldSet>
    <Status error={state.error} loading={state.busy}>{state.busy ? "생성 작업을 등록하는 중이에요." : ""}</Status>
  </Modal>;
}
