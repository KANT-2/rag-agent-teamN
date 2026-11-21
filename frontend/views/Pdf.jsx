import { handlePdfDocSelectChange, handlePdfFormSubmit, handlePdfScrollScroll, handlePdfShowTextChange, handlePdfTocPanelToggle, openStageSetting, reloadPdfPreview } from "../features/data.js";

import { openLabHistory, runPdfLab } from "../features/LabHistory.jsx";

export function Pdf({ hidden }) {
  return (
    <section id="view-pdf" className="view-section" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">PDF 분석</h1>
        <button type="button" className="btn" data-lab-history="pdf" onClick={() => openLabHistory("pdf")} aria-haspopup="dialog">이전 실행</button>
      </header>
      <section id="lab-pdf" className="lab-pane">
        <form id="pdf-form" onSubmit={handlePdfFormSubmit} className="form-stack toolbar keep">
          <div className="inline-form">
            <label>문서
              <select id="pdf-doc-select" onChange={handlePdfDocSelectChange}></select>
            </label>
            <label className="narrow">쪽
              <input id="pdf-page-num" type="number" min="1" defaultValue="1" />
            </label>
            <span id="pdf-page-total" className="small faint pdf-total"></span>
            <button type="submit" className="btn">이동</button>
            <span className="toolbar-gap" aria-hidden="true"></span>
            <button id="pdf-run" type="button" onClick={runPdfLab} className="btn btn-primary" title="현재 쪽의 파싱 결과를 이전 실행 기록에 저장하고 엽니다">이 쪽 파싱 저장</button>
            <button type="button" className="btn btn-sm" data-save-stage="parse" onClick={() => openStageSetting("parse")}>파싱 설정 저장</button>
          </div>
          <div className="inline-form">
            <label className="inline-label small">파서
              <select id="pdf-parser" onChange={reloadPdfPreview}>
                <option value="pymupdf">PyMuPDF 블록</option>
                <option value="pdfplumber">pdfplumber 줄</option>
                <option value="pymupdf4llm">Markdown (pymupdf4llm)</option>
              </select>
            </label>
            <label className="checkbox-label"><input id="pdf-show-text" onChange={handlePdfShowTextChange} type="checkbox" defaultChecked /> 추출 텍스트</label>
            <label className="checkbox-label"><input id="pdf-strip-bc" onChange={reloadPdfPreview} type="checkbox" defaultChecked /> 머리말 경로 제거</label>
            <label className="checkbox-label"><input id="pdf-extract-tables" onChange={reloadPdfPreview} type="checkbox" /> 표 추출</label>
            <label className="checkbox-label"><input id="pdf-extract-images" onChange={reloadPdfPreview} type="checkbox" /> 그림 추출</label>
          </div>
        </form>
        <p id="pdf-status" className="status-text" role="status"></p>
        <div id="pdf-result" className="pdf-viewer" hidden>
          <details id="pdf-toc-panel" onToggle={handlePdfTocPanelToggle} className="toc-panel" open>
            <summary className="toc-head">
              <span>목차</span>
              <span id="pdf-toc-count" className="small faint"></span>
            </summary>
            <p id="pdf-doc-meta" className="small faint toc-doc"></p>
            <nav id="pdf-toc-list" className="toc-tree" aria-label="PDF 목차"></nav>
          </details>
          <div id="pdf-scroll" onScroll={handlePdfScrollScroll} className="pdf-scroll" tabIndex="0" aria-label="PDF 페이지 (스크롤)"></div>
        </div>
      </section>
    </section>
  );
}
