import { useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { RawData } from "../../components/previews.jsx";
import { Button, Empty, LoadState } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { fmtRatio } from "../../lib/format.js";
import { useAsync } from "../../lib/hooks.js";
import { href } from "../../lib/router.js";
import { SimilarityTable } from "../workbench/WorkResults.jsx";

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
    <LoadState loading={values.loading} error={values.error} retry={values.reload}>벡터 값을 불러오는 중입니다.</LoadState>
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
  const { record, rows = [], total = 0, comparison } = result.data || {};
  const selected = rows.find((row) => row.vector_row === selection) || rows[0];
  const preview = kind === "preview";
  const inputLabel = preview ? "텍스트" : "청크";

  function page(next) {
    setOffset(next);
    setSelection(null);
  }

  return <Modal open onClose={onClose} title="임베딩 결과" subtitle={record?.filename || record?.label}
    id="embedding-result">
    <div className="form-stack">
      <LoadState loading={result.loading} error={result.error} retry={result.reload}>저장된 임베딩을 불러오는 중입니다.</LoadState>
      {record && <>
        <p className="small faint">버전 <code>{record.version}</code>{preview && " · 텍스트 비교"}</p>
        {record.sources?.length > 0 && <div className="actions">
          {record.sources.map((source) => <a className="btn btn-sm" key={`${source.kind}-${source.record_id}`}
            href={href("chunking", { kind: source.kind, version: source.record_id })}>
            {source.kind === "preview" ? "청킹 미리보기" : "청킹 버전"} · {source.record_id}
          </a>)}
        </div>}
        {record.embed && <RawData summary="임베딩 설정" data={{ ...record.embed, level: record.level }} />}
        {!rows.length && <Empty>저장된 벡터가 없습니다.</Empty>}
        {selected && <div className="embedding-result-columns">
          <section className="form-stack" aria-label={`${inputLabel} 목록`}>
            <h3>{inputLabel} 목록</h3>
            <ul className="embedding-result-chunks">
              {rows.map((row) => <li key={row.vector_row}>
                <button type="button" className="btn btn-sm" aria-pressed={selected.vector_row === row.vector_row}
                  onClick={() => setSelection(row.vector_row)}>{inputLabel} {row.vector_row + 1}
                  {record.documents?.length > 1 && row.chunk?.source_file && ` · ${row.chunk.source_file}`}
                </button>
              </li>)}
            </ul>
            <ChunkDetails row={selected} />
            {comparison?.query_similarity && <p className="small faint">
              질문 유사도 {fmtRatio(comparison.query_similarity[selected.vector_row])}
            </p>}
          </section>
          <section className="form-stack" aria-label="벡터 상세">
            <h3>벡터 상세</h3>
            <VectorDetails key={selected.vector_row} row={selected} kind={kind} recordId={recordId} />
          </section>
        </div>}
        {comparison?.similarity && <details className="details-block">
          <summary>텍스트 유사도</summary>
          {comparison.query && <p>비교 질문 · {comparison.query}</p>}
          <SimilarityTable labels={comparison.similarity.map((_, index) => String(index + 1))} similarity={comparison.similarity} />
        </details>}
        {(offset > 0 || total > PAGE_SIZE) && <div className="actions">
          <Button className="btn btn-sm" disabled={!offset} onClick={() => page(offset - PAGE_SIZE)}>이전</Button>
          <span className="small faint">{offset + 1}–{Math.min(offset + PAGE_SIZE, total)} / {total}</span>
          <Button className="btn btn-sm" disabled={offset + PAGE_SIZE >= total} onClick={() => page(offset + PAGE_SIZE)}>다음</Button>
        </div>}
      </>}
    </div>
  </Modal>;
}
