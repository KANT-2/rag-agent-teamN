import { VersionStory } from '../../components/VersionStory.jsx';
import { Modal } from "../../components/Modal.jsx";
import { HitList } from "../../components/previews.jsx";
import { Empty, LoadState } from "../../components/ui.jsx";
import { api } from "../../lib/api.js";
import { fmtMs } from "../../lib/format.js";
import { useAsync } from "../../lib/hooks.js";
import { LAB_STAGE_LABELS } from "../../lib/labels.js";
import { VersionLink } from "../labs/LabVersions.jsx";

const METHODS = { bm25: "단어로 찾기", dense: "뜻으로 찾기", hybrid: "뜻과 단어로 함께 찾기", fusion: "결과 합치기", rerank: "다시 순위 매기기" };

function SearchResultBody({ result, record }) {
  const { search, settings, source, pdf_sources: pdfSources } = result;
  const hits = search.retrieval || [];
  const method = METHODS[settings.method] || record.method_label || settings.method;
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
        {settings.top_k != null && <div><dt>질문마다 고른 조각 수</dt><dd>{settings.top_k}</dd></div>}
        {settings.level && <div><dt>조각을 나눈 단위</dt><dd>{settings.level}</dd></div>}
        {settings.index && <div><dt>검색용 변환</dt><dd>준비한 문서 조각을 써요</dd></div>}
      </dl>
      {Object.keys(settings).length > 0 && <details className="details-block">
        <summary>저장된 검색 설정</summary>
        <pre className="code-box">{JSON.stringify(settings, null, 2)}</pre>
      </details>}
    </section>
    <section className="form-stack" aria-label="검색 결과 순위">
      <div className="block-head"><h3>검색 결과</h3>
        <span className="small faint">찾은 조각 {hits.length.toLocaleString("ko")}개
          {search.total_ms != null && ` · ${(search.total_ms/1000).toFixed(2)}초`}</span>
      </div>
      {hits.length ? <HitList className="rows retrieval-result-hits" hits={hits} indexVersion={indexVersion} pdfSources={pdfSources} />
        : <div className="empty-journey"><p>일치하는 조각이 없어요. 같은 문서에서 질문 단어를 짧게 바꾸거나 후보 수를 늘려 보세요.</p><a className="btn" href="/retrieval">질문과 설정 바꾸기</a></div>}
    </section>
  </div>;
}

export function SearchResultDialog({ record, onClose }) {
  const { kind, record_id } = record;
  const result = useAsync((signal) => api("/data/versions/search/result", { signal, query: { kind, record_id } }),
    [kind, record_id], { keep: false });
  return <Modal open title="저장된 검색 결과" subtitle={record.question || "질문과 근거 조각을 나란히 봐요"} onClose={onClose}>
    <LoadState loading={result.loading} error={result.error} retry={result.reload}>검색 결과를 불러오는 중이에요.</LoadState>
    <VersionStory stage="retrieval" record={record}/>
    {result.data && <SearchResultBody record={record} result={result.data} />}
  </Modal>;
}
