import { handleRetFormSubmit, openStageSetting } from "../features/data.js";

import { openLabHistory } from "../features/LabHistory.jsx";

export function Retrieval({ hidden }) {
  return (
    <section id="view-retrieval" className="view-section" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">검색</h1>
        <button type="button" className="btn" data-lab-history="retrieval" onClick={() => openLabHistory("retrieval")} aria-haspopup="dialog">이전 실행</button>
      </header>
      <section id="lab-retrieval" className="lab-pane">
        <form id="ret-form" onSubmit={handleRetFormSubmit} className="form-stack keep">
          <div className="query-bar">
            <label htmlFor="ret-question" className="sr-only">질문</label>
            <input id="ret-question" type="text" placeholder="예: 토너 교체 방법" required />
            <button id="ret-run" type="submit" className="btn btn-primary" disabled>검색</button>
          </div>
          <div className="inline-form">
            <label>인덱스
              <select id="ret-index" required></select>
            </label>
            <label>방식
              <select id="ret-method">
                <option value="dense">벡터 (Dense)</option>
                <option value="bm25">BM25</option>
                <option value="hybrid">하이브리드 (RRF)</option>
              </select>
            </label>
            <label className="narrow">Top-K
              <input id="ret-topk" type="number" min="1" max="500" defaultValue="10" />
            </label>
            <label className="checkbox-label"><input id="ret-model-filter" type="checkbox" defaultChecked /> 모델명 필터</label>
            <label className="checkbox-label"><input id="ret-rerank" type="checkbox" /> Rerank</label>
            <button type="button" className="btn" data-save-stage="retrieval" onClick={() => openStageSetting("retrieval")}>검색 설정 저장</button>
          </div>
        </form>
        <p id="ret-index-empty" className="note" hidden>검색하려면 준비된 인덱스가 필요합니다. <a href="#playground">인덱스 빌드</a></p>
        <p id="ret-status" className="status-text" role="status"></p>
        <section id="ret-result" className="block" hidden>
          <div className="block-head">
            <h2>검색 결과</h2>
            <span id="ret-meta" className="mono small faint"></span>
          </div>
          <ol id="ret-list" className="rows"></ol>
        </section>
      </section>
    </section>
  );
}
