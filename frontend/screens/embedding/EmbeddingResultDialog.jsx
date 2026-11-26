import { VersionStory } from '../../components/VersionStory.jsx';
import { EmbeddingLearning } from "../../components/EmbeddingLearning.jsx";
import { useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { RawData } from "../../components/previews.jsx";
import { Button, Empty, LoadState } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { useAsync } from "../../lib/hooks.js";
import { VersionLink } from "../labs/LabVersions.jsx";

const PAGE_SIZE = 12;

function VectorDetails({ row, kind, recordId }) {
  const [showValues, setShowValues] = useState(false);
  const values = useAsync((signal) => api("/data/versions/embedding/result", {
    signal, query: { kind, record_id: recordId, vector_row: row.vector_row },
  }), [kind, recordId, row.vector_row], { enabled: showValues, keep: false });
  const visible = values.data?.values || row.head;
  return <div className="form-stack">
    <dl className="embedding-result-metadata">
      <dt>모델</dt><dd>{row.model || "—"}</dd>
      <dt>차원</dt><dd>{row.dimension.toLocaleString("ko")}</dd>
      <dt>벡터 크기</dt><dd>{row.norm.toLocaleString("ko", { maximumFractionDigits: 6 })}</dd>
      {row.index && <><dt>인덱스</dt><dd>{row.index}</dd></>}
    </dl>
    <p className="small">{values.data ? "전체 벡터 값" : `앞 ${row.head.length}차원`}</p>
    <pre className="code-box embedding-vector-values">{JSON.stringify(visible)}</pre>
    <LoadState loading={values.loading} error={values.error} retry={values.reload}>벡터 값을 불러오는 중이에요.</LoadState>
    {row.dimension > row.head.length && <Button className="btn btn-sm" aria-expanded={showValues}
      onClick={() => setShowValues(!showValues)}>{showValues ? "전체 벡터 값 닫기" : "전체 벡터 값 보기"}</Button>}
  </div>;
}

function ChunkDetails({ row }) {
  if (!row) return null;
  const chunk = row.chunk;
  const pages = chunk?.pdf_pages;
  return <div className="form-stack">
    {chunk && <p className="small faint">{[chunk.source_file, chunk.level, pages?.length && `PDF ${pages.join(", ")}쪽`]
      .filter(Boolean).join(" · ")}</p>}
    <div className="embedding-result-text">{chunk?.text ?? row.text}</div>
    {chunk && row.text && chunk.text !== row.text && <details>
      <summary>실제 임베딩 입력 텍스트</summary>
      <div className="embedding-result-text">{row.text}</div>
    </details>}
  </div>;
}

export function EmbeddingResultDialog({ kind, recordId, onClose }) {
  const [offset, setOffset] = useState(0);
  const [selection, setSelection] = useState(null);
  const result = useAsync((signal) => api("/data/versions/embedding/result", {
    signal, query: { kind, record_id: recordId, offset, limit: PAGE_SIZE },
  }), [kind, recordId, offset], { keep: false });
  const { record, rows = [], total = 0 } = result.data || {};
  const selected = rows.find((row) => row.vector_row === selection) || rows[0];

  function page(next) {
    setOffset(next);
    setSelection(null);
  }

  return <Modal open onClose={onClose} title="검색용 변환 결과" subtitle={record?.documents?.length?`문서 ${record.documents.length}개를 검색할 수 있게 바꿨어요`:"글의 뜻을 숫자로 바꾼 결과예요"}
    id="embedding-result">
    <div className="form-stack">
      <LoadState loading={result.loading} error={result.error} retry={result.reload}>저장된 임베딩을 불러오는 중이에요.</LoadState>
      {record && <>
        <details><summary>기술 정보</summary><code>{record.version}</code></details>
        {record.sources?.length > 0 && <div className="actions">
          {record.sources.map((source) => <VersionLink key={`${source.kind}-${source.record_id}`}
            record={{ ...source, stage: "chunking" }} label="입력 청킹 버전" />)}
        </div>}
    <VersionStory stage="embedding" record={record || {kind,record_id:recordId}}/>
        <EmbeddingLearning record={record} sourceKind={kind} recordId={recordId} />
        {record.embed && <RawData summary="임베딩 설정" data={{ ...record.embed, level: record.level }} />}
        {!rows.length && <Empty>저장된 벡터가 없어요.</Empty>}
        {selected && <div className="embedding-result-columns">
          <section className="form-stack" aria-label="조각 목록">
            <h3>조각 목록</h3>
            <ul className="embedding-result-chunks">
              {rows.map((row) => <li key={row.vector_row}>
                <button type="button" className="btn btn-sm" aria-pressed={selected.vector_row === row.vector_row}
                  onClick={() => setSelection(row.vector_row)}>청크 {row.vector_row + 1}
                  {record.documents?.length > 1 && row.chunk?.source_file && ` · ${row.chunk.source_file}`}
                </button>
              </li>)}
            </ul>
            <ChunkDetails row={selected} />
          </section>
          <section className="form-stack" aria-label="벡터 상세">
            <h3>벡터 상세</h3>
            <VectorDetails key={selected.vector_row} row={selected} kind={kind} recordId={recordId} />
          </section>
        </div>}
        {(offset > 0 || total > PAGE_SIZE) && <div className="actions">
          <Button className="btn btn-sm" disabled={!offset} onClick={() => page(offset - PAGE_SIZE)}>이전</Button>
          <span className="small faint">{offset + 1}–{Math.min(offset + PAGE_SIZE, total)} / {total}</span>
          <Button className="btn btn-sm" disabled={offset + PAGE_SIZE >= total} onClick={() => page(offset + PAGE_SIZE)}>다음</Button>
        </div>}
      </>}
    </div>
  </Modal>;
}
