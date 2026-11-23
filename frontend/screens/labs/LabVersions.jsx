import { href } from "../../lib/router.js";

const STAGE_LABEL = { pdf: "PDF 파싱", chunking: "청킹", embedding: "임베딩", retrieval: "검색" };

export function VersionLink({ record }) {
  return <a className="btn btn-sm" href={href(record.stage, { version: record.record_id, kind: record.kind })}>
    {STAGE_LABEL[record.stage]} 버전 · {record.record_id}
  </a>;
}
