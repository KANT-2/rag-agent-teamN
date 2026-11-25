import { FieldNote, FieldSet } from "../../components/form.jsx";
import { VersionPicker, versionSummary } from "../labs/CreateDialog.jsx";
import { workPath } from "./work-api.js";

const dataStage = { parse: "pdf", chunking: "chunking", embed: "embedding" };
const keyOf = (record) => JSON.stringify([record.kind, record.record_id, record.filename]);
const filesOf = (record) => record.documents?.length ? record.documents : [record.filename];

export function sourceSelection(work, selected) {
  const names = selected.flatMap(filesOf);
  return names.length === new Set(names).size && names.length === work.source_files.length
    && work.source_files.every((name) => names.includes(name));
}

export function sourceRefs(selected, stage) {
  return selected.map(({ kind, record_id, filename }) => ({ kind, record_id,
    ...(stage === "parse" ? { filename } : {}) }));
}

export function DataResultPicker({ work, stage, selected, onChange, blocked }) {
  const label = { parse: "PDF 분석", chunking: "청킹", embed: "임베딩" }[stage];
  return <FieldSet disabled={blocked} legend="데이터 탭의 저장 결과">
    <FieldNote>이 작업의 PDF 결과를 모두 선택하세요. 여러 PDF는 같은 설정으로 만든 결과를 조합할 수 있습니다.
      {stage !== "parse" && " 선택 결과를 만들 때 사용한 앞 단계 결과도 함께 불러옵니다."}
      {stage === "embed" && " 저장된 벡터로 색인하며 임베딩 모델을 다시 호출하지 않습니다."}</FieldNote>
    <VersionPicker stage={dataStage[stage]} path={`${workPath(work.work_id, stage)}/sources`} label={label}
      placeholder="문서 이름 또는 버전" name="work-data-source" multiple selected={selected}
      onSelect={(record) => onChange(selected.some((item) => keyOf(item) === keyOf(record))
        ? selected.filter((item) => keyOf(item) !== keyOf(record)) : [...selected, record])}
      describe={(record) => ({ title: record.filename, summary: versionSummary(record,
        record.parser_label, record.method, record.model, record.chunk_count != null ? `${record.chunk_count}개 청크` : null) })} />
    {selected.length > 0 && <div className="form-stack" aria-label="선택한 데이터 결과">
      {selected.map((record) => <div className="actions" key={keyOf(record)}>
        <span className="small">{record.alias || record.version} · {record.filename}</span>
        <button className="btn btn-sm" type="button" aria-label={`${record.alias || record.version} 선택 해제`}
          onClick={() => onChange(selected.filter((item) => keyOf(item) !== keyOf(record)))}>선택 해제</button>
      </div>)}
    </div>}
    {!sourceSelection(work, selected) && <p className="note">각 PDF가 한 번씩 포함되도록 선택하세요. 대상: {work.source_files.join(", ")}</p>}
  </FieldSet>;
}
