import { handleArtifactFilterSubmit, handleArtifactRowFormSubmit, handleCategoryChange, handleDownloadArtifactClick, handleImportArtifactsClick, handleNextPageClick, handlePreviousPageClick } from "../features/artifacts.js";

export function Artifacts({ hidden }) {
  return (
    <section id="view-artifacts" className="view-section is-loading" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">산출물</h1>
        <div className="actions">
          <button id="import-artifacts" onClick={handleImportArtifactsClick} className="btn btn-quiet" type="button">이전 파일 가져오기</button>
        </div>
      </header>
      <div className="split">
        <section className="list-pane" aria-label="산출물 목록">
          <form id="artifact-filter" onSubmit={handleArtifactFilterSubmit} className="filter keep">
            <label htmlFor="category" className="sr-only">유형</label>
            <select id="category" onChange={handleCategoryChange}>
              <option value="runs">질문 실행</option>
              <option value="experiments">실험 결과</option>
              <option value="traces">Trace 입출력</option>
              <option value="indexes">인덱스 · 청크 · 벡터</option>
              <option value="parsed">PDF 파싱</option>
            </select>
            <div className="query-bar small-bar">
              <label htmlFor="artifact-search" className="sr-only">이름 또는 ID</label>
              <input id="artifact-search" type="search" placeholder="이름 또는 ID" />
              <button type="submit" className="btn">찾기</button>
            </div>
          </form>
          <p id="artifact-status" className="status-text" role="status"></p>
          <ul id="artifact-list" className="file-list"></ul>
          <div id="artifact-pagination" className="pagination" hidden>
            <button id="previous-page" onClick={handlePreviousPageClick} className="btn btn-quiet btn-sm" type="button">이전</button>
            <span id="page-number" className="small faint"></span>
            <button id="next-page" onClick={handleNextPageClick} className="btn btn-quiet btn-sm" type="button">다음</button>
          </div>
        </section>

        <section className="detail-pane" aria-label="산출물 내용">
          <p id="artifact-detail-status" className="status-text" role="status">왼쪽 목록에서 산출물을 고르세요.</p>
          <div id="artifact-detail" hidden>
            <div className="detail-head with-aside">
              <div>
                <h2 id="artifact-title" className="mono" tabIndex="-1"></h2>
                <p id="artifact-meta" className="mono small faint"></p>
              </div>
              <button id="download-artifact" onClick={handleDownloadArtifactClick} className="btn btn-sm" type="button">다운로드</button>
            </div>
            <form id="artifact-row-form" onSubmit={handleArtifactRowFormSubmit} className="inline-form row-form" hidden>
              <label htmlFor="artifact-row">행</label>
              <input id="artifact-row" type="number" min="1" step="1" required />
              <span id="artifact-row-count" className="small faint"></span>
              <button type="submit" className="btn btn-sm">이동</button>
            </form>
            <section id="artifact-provenance" className="prov-card" aria-label="출처" hidden></section>
            <div id="artifact-synopsis" hidden></div>
            <details id="artifact-json" className="details-block">
              <summary>원본 데이터</summary>
              <pre id="artifact-data" className="code-box tall"></pre>
            </details>
          </div>
        </section>
      </div>
    </section>
  );
}
