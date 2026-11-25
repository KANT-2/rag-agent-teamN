/** Resolve the actual saved vector source, including imported/older results. */
export function embeddingLocation({ indexVersion, index, sourceKind, recordId, record, result }) {
  const kind = record?.kind || sourceKind || (result?.attempt_id ? 'work' : null);
  return {
    index_version: indexVersion || result?.index_version || result?.summary?.index_version ||
      result?.rows?.find(row => row.index_version)?.index_version ||
      (kind === 'index' ? record?.record_id || recordId : null) || null,
    index: index || null,
    source_kind: kind,
    record_id: record?.record_id || recordId || result?.attempt_id || null,
  };
}
