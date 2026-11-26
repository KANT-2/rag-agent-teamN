import { VersionStory } from '../../components/VersionStory.jsx';
import { Modal } from "../../components/Modal.jsx";
import { HitList } from "../../components/previews.jsx";
import { Empty, LoadState } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { fmtMs } from "../../lib/format.js";
import { useAsync } from "../../lib/hooks.js";
import { LAB_STAGE_LABELS } from "../../lib/labels.js";
import { VersionLink } from "../labs/LabVersions.jsx";

const METHODS = { bm25: "BM25", dense: "벡터 검색", hybrid: "하이브리드", fusion: "퓨전", rerank: "재정렬" };

function SearchResultBody({ result, record }) {
  const { search, settings, source, pdf_sources: pdfSources } = result;
  const hits = search.retrieval || [];
  const method = record.method_label || METHODS[settings.method] || settings.method;
  const indexVersion = search.index_version || (source?.kind === "index" ? source.record_id : null);
  return <div className="work-preview-columns">
    <section className="form-stack" aria-label="검색 입력 및 설정">
      <div className="block-head version-metadata"><h3>검색 입력</h3><details><summary>기술 정보</summary><code>{record.record_id}</code></details></div>
      <p className="retrieval-result-question">{search.question || record.question || "—"}</p>
      {source && <div className="version-metadata">
        {source.stage === "chunking" || source.stage === "embedding" ? <VersionLink record={source} />
          : <span>{LAB_STAGE_LABELS[source.stage] || source.stage} · 준비한 검색 색인</span>}
      </div>}
      <dl className="facts">
        {method && <div><dt>검색 방식</dt><dd>{method}</dd></div>}
        {settings.top_k != null && <div><dt>결과 수 (Top-K)</dt><dd>{settings.top_k}</dd></div>}
        {settings.level && <div><dt>청킹 계층</dt><dd>{settings.level}</dd></div>}
        {settings.index && <div><dt>임베딩 인덱스</dt><dd>{settings.index}</dd></div>}
      </dl>
      {Object.keys(settings).length > 0 && <details className="details-block">
        <summary>저장된 검색 설정</summary>
        <pre className="code-box">{JSON.stringify(settings, null, 2)}</pre>
      </details>}
    </section>
    <section className="form-stack" aria-label="검색 결과 순위">
      <div className="block-head"><h3>검색 결과</h3>
        <span className="small faint">{hits.length.toLocaleString("ko")}건
          {search.total_ms != null && ` · ${fmtMs(search.total_ms)}`}</span>
      </div>
      {hits.length ? <HitList className="rows retrieval-result-hits" hits={hits} indexVersion={indexVersion} pdfSources={pdfSources} />
        : <Empty>검색 결과가 없어요.</Empty>}
    </section>
  </div>;
}

export function SearchResultDialog({ record, onClose }) {
  const { kind, record_id } = record;
  const result = useAsync((signal) => api("/data/versions/search/result", { signal, query: { kind, record_id } }),
    [kind, record_id], { keep: false });
  return <Modal open title="저장된 검색 결과" subtitle={record.alias} onClose={onClose}>
    <LoadState loading={result.loading} error={result.error} retry={result.reload}>검색 결과를 불러오는 중이에요.</LoadState>
    <VersionStory stage="retrieval" record={record}/>
    {result.data && <SearchResultBody record={record} result={result.data} />}
  </Modal>;
}
