import { useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { Button, Empty, LoadState, Status } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { fmtTime } from "../../lib/format.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { CatalogPager, useCatalogPaging } from "../labs/VersionCatalog.jsx";

export const SEARCH_SOURCES = {
  chunking: { label: "청킹", method: "BM25", count: "청크" },
  embedding: { label: "임베딩", method: "벡터 검색", count: "벡터" },
};

function SearchSourcePicker({ stage, selected, onSelect }) {
  const paging = useCatalogPaging(6);
  const { query, offset, size } = paging;
  const list = useAsync((signal) => api(`/data/versions/${stage}`, { signal, query: {
    status: "done", reusable: stage === "embedding" ? true : null, search: query, offset, limit: size,
  } }), [stage, query, offset], { keep: false });
  const label = SEARCH_SOURCES[stage].label;
  const records = list.data?.records || [];

  return <div className="form-stack">
    <label className="inline-label version-catalog-search">{label} 버전 검색
      <input type="search" placeholder="문서명 또는 버전" maxLength={240} value={paging.search}
        onKeyDown={(event) => { if (event.key === "Enter" && !event.nativeEvent.isComposing) event.preventDefault(); }}
        onChange={(event) => paging.setSearch(event.target.value)} />
    </label>
    {selected && <p className="small version-picker-selection">선택한 버전 · {selected.filename && `${selected.filename} · `}
      <code>{selected.version || selected.record_id}</code></p>}
    <LoadState loading={list.loading} error={list.error} retry={list.reload}>
      완료된 {label} 버전을 불러오는 중입니다.
    </LoadState>
    {list.data && !records.length && <Empty>선택할 {label} 버전이 없습니다.</Empty>}
    {records.length > 0 && <ul className="rows version-picker-options">
      {records.map((record) => {
        const count = stage === "chunking" ? record.chunk_count : record.vector_count;
        const summary = [record.method || record.model, count != null && `${SEARCH_SOURCES[stage].count} ${count.toLocaleString("ko")}개`,
          record.created_at && fmtTime(record.created_at)].filter(Boolean).join(" · ");
        return <li key={`${record.kind}-${record.record_id}`}>
          <label className="retrieval-source-option">
            <input type="radio" name="retrieval-source"
              checked={record.kind === selected?.kind && record.record_id === selected?.record_id}
              onChange={() => onSelect(record)} />
            <span><strong>{record.filename || (record.kind === "index" ? "공유 인덱스" : `${label} 버전`)}</strong>
              <code>{record.version || record.record_id}</code>
              {summary && <span className="small faint">{summary}</span>}
            </span>
          </label>
        </li>;
      })}
    </ul>}
    <CatalogPager offset={offset} size={size} total={list.data?.total || 0} busy={list.loading}
      onPage={paging.setOffset} label={`${label} 버전 선택 페이지`} />
  </div>;
}

export function SearchSetupDialog({ initial, onClose, onQueued, onOpenResult }) {
  const [stage, setStage] = useState(initial.source?.stage || "chunking");
  const [source, setSource] = useState(initial.source || null);
  const [question, setQuestion] = useState(initial.question || "");
  const [topK, setTopK] = useState(initial.request?.top_k ?? 10);
  const [input, setInput] = useState(initial.request?.level || initial.request?.index || "");
  const retrySource = useAsync((signal) => api(`/data/versions/${stage}`, { signal, query: {
    status: "done", reusable: stage === "embedding" ? true : null, search: source.record_id, limit: 6,
  } }), [stage, source?.record_id], { enabled: Boolean(source && source === initial.source), keep: false });
  const record = retrySource.data?.records.find((candidate) =>
    candidate.kind === source?.kind && candidate.record_id === source?.record_id) || source;
  const inputLabel = stage === "chunking" ? "청킹 계층" : "임베딩 인덱스";
  const inputNames = stage === "chunking" ? (record?.chunking?.levels || []).map(({ name }) => name) : record?.indexes || [];
  const inputOptions = [...new Set(input ? [...inputNames, input] : inputNames)];
  const query = question.trim();
  const count = Number(topK);
  const valid = Boolean(source && query && Number.isInteger(count) && count >= 1 && count <= 500);
  const body = valid ? {
    stage, source: { kind: source.kind, record_id: source.record_id }, question: query, top_k: count,
    [stage === "chunking" ? "level" : "index"]: input || null,
  } : null;
  const matches = useAsync(async (signal) => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    signal.throwIfAborted();
    return api("/data/versions/search/matches", { method: "POST", body, signal });
  }, [stage, source?.kind, source?.record_id, query, count, input], { enabled: valid, keep: false });
  const existing = matches.data?.selected;
  const [enqueue, job] = useAction(async () => {
    await api("/data/versions/search/jobs", { method: "POST", sendKey: true, body });
    onQueued();
  });

  return <Modal open title="새 검색" onClose={onClose} as="form" bodyProps={{
    id: "search-setup", onSubmit: (event) => {
      event.preventDefault();
      if (matches.data) enqueue();
    },
  }} footer={<>
    <Button className="btn btn-quiet" onClick={onClose}>취소</Button>
    {existing && <Button onClick={() => onOpenResult(existing)}>기존 결과 열기</Button>}
    <Button type="submit" form="search-setup" className="btn btn-primary" disabled={!matches.data} busy={job.busy}>
      {existing ? "다시 검색" : "검색 시작"}
    </Button>
  </>}>
    <fieldset className="form-stack chunk-source-picker">
      <legend>입력 버전</legend>
      <label className="inline-label">검색 방식
        <select aria-label="검색 방식" value={stage} onChange={(event) => {
          setStage(event.target.value);
          setSource(null);
          setInput("");
        }}>
          {Object.entries(SEARCH_SOURCES).map(([id, { label, method }]) =>
            <option key={id} value={id}>{method} · {label} 버전</option>)}
        </select>
      </label>
      <SearchSourcePicker key={stage} stage={stage} selected={record} onSelect={(selected) => {
        setSource(selected);
        if (selected.kind !== source?.kind || selected.record_id !== source?.record_id) setInput("");
      }} />
    </fieldset>
    <fieldset className="form-stack retrieval-setup-section">
      <legend>검색 설정</legend>
      <LoadState loading={retrySource.loading} error={retrySource.error} retry={retrySource.reload}>
        선택한 입력 버전의 설정을 불러오는 중입니다.
      </LoadState>
      <label className="field">질문
        <textarea value={question} rows={3} maxLength={4000} placeholder="예: 토너 교체 방법" required
          onChange={(event) => setQuestion(event.target.value)} />
      </label>
      <div className="inline-form">
        <label className="inline-label">결과 수 (Top-K)
          <input className="retrieval-top-k" type="number" min={1} max={500} value={topK} required
            onChange={(event) => setTopK(event.target.value)} />
        </label>
        {inputOptions.length > 0 && <label className="inline-label">{inputLabel}
          <select aria-label={inputLabel} value={input} onChange={(event) => setInput(event.target.value)}>
            <option value="">기본값</option>
            {inputOptions.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>}
      </div>
    </fieldset>
    <LoadState loading={matches.loading} error={matches.error} retry={matches.reload}>같은 입력과 설정의 검색 기록을 확인하는 중입니다.</LoadState>
    {existing && <p className="note version-metadata">같은 질문, 입력 버전과 설정으로 저장한 검색 결과가 있습니다.
      {" "}<code>{existing.version || existing.record_id}</code></p>}
    <Status error={job.error} />
  </Modal>;
}
