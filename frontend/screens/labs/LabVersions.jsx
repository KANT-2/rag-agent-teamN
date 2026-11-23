import { href } from "../../lib/router.js";

const STAGE_LABEL = { pdf: "PDF 파싱", chunking: "청킹", embedding: "임베딩", retrieval: "검색" };

export function VersionLink({ record, label = `${STAGE_LABEL[record.stage]} 버전` }) {
  return <a className="version-link" href={href(record.stage, { version: record.record_id, kind: record.kind, doc: record.filename })}>
    <strong>{label}</strong>
    <code>{record.record_id}</code>
  </a>;
}
