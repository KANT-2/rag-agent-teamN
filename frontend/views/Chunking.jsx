import { handleChunkFormSubmit, openStageSetting } from "../features/data.js";

import { openLabHistory } from "../features/LabHistory.jsx";

export function Chunking({ hidden }) {
  return (
    <section id="view-chunking" className="view-section" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">청킹</h1>
        <button type="button" className="btn" data-lab-history="chunking" onClick={() => openLabHistory("chunking")} aria-haspopup="dialog">이전 실행</button>
      </header>
      <section id="lab-chunking" className="lab-pane">
        <header className="lab-intro">
          <h2>검색에 쓸 문서 조각 만들기</h2>
          <p>PDF 쪽을 나눈 다음 청크를 임베딩 화면으로 보내세요. 그때의 청킹 설정으로 문서 전체를 색인해 같은 청크가 실제 검색에서 몇 위에 나오는지 볼 수 있습니다.</p>
        </header>
        <form id="chunk-form" onSubmit={handleChunkFormSubmit} className="inline-form toolbar keep">
          <label>문서
            <select id="chunk-doc-select"></select>
          </label>
          <label className="narrow">PDF 쪽
            <input id="chunk-page" type="number" min="1" defaultValue="1" />
          </label>
          <label>파서
            <select id="chunk-parser">
              <option value="pymupdf">PyMuPDF 블록</option>
              <option value="pdfplumber">pdfplumber 줄</option>
              <option value="pymupdf4llm">Markdown (pymupdf4llm)</option>
            </select>
          </label>
          <label>구조 프리셋
            <select id="chunk-preset"></select>
          </label>
          <button type="submit" className="btn btn-primary">이 페이지 나누기</button>
          <button type="button" className="btn" data-save-stage="chunking" onClick={() => openStageSetting("chunking")}>청킹 설정 저장</button>
        </form>
        <details id="chunk-cfg-details" className="options chunk-cfg">
          <summary id="chunk-cfg-summary">청킹 계층 설정</summary>
          <div id="chunk-pipeline"></div>
        </details>
        <p id="chunk-status" className="status-text" role="status"></p>
        <div id="chunk-result" className="two-col" hidden>
          <section className="block">
            <div className="block-head"><h2>페이지 원문</h2></div>
            <div id="chunk-stats" className="kv-box"></div>
            <pre id="chunk-page-text" className="code-box tall" tabIndex="0" aria-label="페이지 원문"></pre>
          </section>
          <section className="block">
            <div className="block-head">
              <h2>이 페이지를 포함한 청크</h2>
              <span className="mono small faint"><span id="chunk-count">0</span>개</span>
            </div>
            <div id="chunk-lanes" className="chunk-lanes" aria-label="쪽 안의 청크 위치 (계층별)"></div>
            <div id="chunk-list" className="chunk-levels"></div>
          </section>
        </div>
      </section>
    </section>
  );
}
