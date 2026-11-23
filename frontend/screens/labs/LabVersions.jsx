import { LAB_STAGE_LABELS } from "../../lib/labels.js";
import { href } from "../../lib/router.js";

export function VersionLink({ record, label = `${LAB_STAGE_LABELS[record.stage]} 버전` }) {
  return <a className="version-link" href={href(record.stage, { version: record.record_id, kind: record.kind, doc: record.filename })}>
    <strong>{label}</strong>
    <code>{record.record_id}</code>
  </a>;
}
