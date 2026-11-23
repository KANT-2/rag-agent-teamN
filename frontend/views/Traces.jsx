import { handleCmpRunBtnClick, handleCmpSourceChange, handleCmpSwapBtnClick, handleTraceFilterSubmit, handleTraceMoreClick, handleTraceTabsKeyDown, handleTracesRefreshClick, reloadTraceList, switchTraceTab } from "../features/trace.js";

export function Traces({ hidden }) {
  return (
    <section id="view-traces" className="view-section is-loading" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">Trace</h1>
        <div className="actions">
          <button id="traces-refresh" onClick={handleTracesRefreshClick} type="button" className="btn">새로고침</button>
        </div>
      </header>

      <div className="tabs" role="tablist" aria-label="Trace 보기" onKeyDown={handleTraceTabsKeyDown}>
        <button id="trace-stages-tab" type="button" className="tab-btn" data-trace-tab="stages" onClick={() => switchTraceTab("stages")} role="tab" aria-selected="true" aria-controls="trace-tab-stages">단계</button>
        <button id="trace-compare-tab" type="button" className="tab-btn" data-trace-tab="compare" onClick={() => switchTraceTab("compare")} role="tab" aria-selected="false" aria-controls="trace-tab-compare" tabIndex={-1}>실행 비교</button>
      </div>

      <div id="trace-tab-stages" className="split" role="tabpanel" aria-labelledby="trace-stages-tab">
        <section className="list-pane" aria-label="Trace 목록">
          <form id="trace-filter" onSubmit={handleTraceFilterSubmit} className="filter keep" role="search">
            <div className="query-bar small-bar">
              <label htmlFor="trace-search" className="sr-only">질문으로 찾기</label>
              <input id="trace-search" type="search" placeholder="질문으로 찾기" />
              <button type="submit" className="btn">찾기</button>
            </div>
            <div className="filter-row">
              <label htmlFor="trace-source" className="sr-only">종류</label>
              <select id="trace-source" onChange={reloadTraceList}>
                <option value="manual">직접 실행한 질의</option>
                <option value="experiment">실험 실행</option>
                <option value="index">인덱스 빌드</option>
                <option value="all">전체</option>
              </select>
              <label className="checkbox-label"><input id="trace-errors" onChange={reloadTraceList} type="checkbox" /> 오류만</label>
            </div>
          </form>
          <p id="trace-list-status" className="status-text" role="status"></p>
          <p id="trace-list-count" className="small faint list-count"></p>
          <ul id="trace-list" className="file-list"></ul>
          <button id="trace-more" onClick={handleTraceMoreClick} type="button" className="btn btn-quiet btn-sm more-btn" hidden>더 보기</button>
        </section>

        <section className="detail-pane">
          <p id="trace-detail-status" className="status-text" role="status">Trace를 고르세요.</p>
          <div id="trace-detail" hidden>
            <div className="detail-head">
              <h2 id="trace-detail-title" tabIndex="-1"></h2>
              <p id="trace-detail-meta" className="small faint"></p>
            </div>
            <section className="trace-section" aria-label="파이프라인 흐름">
              <div className="block-head">
                <h3 className="sub-label">흐름</h3>
                <div className="legend small">
                  <span><i className="lg-node"></i>실행됨</span>
                  <span><i className="lg-ghost"></i>이번 실행에서 안 씀</span>
                  <span><i className="lg-slow"></i>가장 오래 걸림</span>
                </div>
              </div>
              <div id="trace-graph" className="chart trace-graph" role="region" tabIndex="0" aria-label="파이프라인 흐름도"></div>
              <p id="trace-scroll-hint" className="small faint" hidden>가로로 스크롤해 나머지 단계를 볼 수 있습니다.</p>
            </section>
            <section className="trace-section" aria-label="단계별 시간">
              <h3 className="sub-label">시간</h3>
              <div id="trace-stage-list" className="waterfall"></div>
            </section>
            <div id="trace-stage-detail" className="stage-detail" hidden>
              <div className="block-head">
                <h3 id="stage-name-title" className="mono" tabIndex="-1"></h3>
                <div className="meta-line">
                  <span id="stage-status-tag" className="tag"></span>
                  <span id="stage-dur-tag" className="tag"></span>
                  <span id="stage-cache-tag" className="tag" hidden></span>
                </div>
              </div>
              <div id="stage-artifact-links" className="actions"></div>
              <div id="stage-error-wrap" className="error-box" hidden>
                <h4>오류</h4>
                <pre id="stage-error-text"></pre>
              </div>
              <div id="stage-view" className="stage-view" aria-live="polite"></div>
              <details className="details-block" id="stage-raw">
                <summary>원시 데이터</summary>
                <div className="io-grid">
                  <div>
                    <h4 className="sub-label">입력</h4>
                    <pre id="stage-input-json" className="code-box"></pre>
                  </div>
                  <div>
                    <h4 className="sub-label">출력</h4>
                    <pre id="stage-output-json" className="code-box"></pre>
                  </div>
                </div>
                <h4 className="sub-label">설정 스냅샷</h4>
                <pre id="stage-config-json" className="code-box"></pre>
              </details>
            </div>
          </div>
        </section>
      </div>

      <div id="trace-tab-compare" role="tabpanel" aria-labelledby="trace-compare-tab" hidden>
        <div className="inline-form toolbar keep cmp-pickers">
          <label className="cmp-source-label">종류
            <select id="cmp-source" onChange={handleCmpSourceChange}>
              <option value="manual">직접 실행한 질의</option>
              <option value="experiment">실험 실행</option>
              <option value="all">전체</option>
            </select>
          </label>
          <div className="combo" id="cmp-combo-a">
            <label htmlFor="cmp-a-input" className="combo-label"><span className="slot">A</span>실행</label>
            <div className="combo-box">
              <input id="cmp-a-input" type="text" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="cmp-a-list" autoComplete="off" spellCheck="false" placeholder="질문으로 찾기" />
              <ul id="cmp-a-list" className="combo-list" role="listbox" aria-label="실행 A 후보" hidden></ul>
            </div>
            <input id="cmp-run-a" type="hidden" />
          </div>
          <button id="cmp-swap-btn" onClick={handleCmpSwapBtnClick} type="button" className="btn btn-quiet" aria-label="A와 B 바꾸기">⇄</button>
          <div className="combo" id="cmp-combo-b">
            <label htmlFor="cmp-b-input" className="combo-label"><span className="slot b">B</span>실행</label>
            <div className="combo-box">
              <input id="cmp-b-input" type="text" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="cmp-b-list" autoComplete="off" spellCheck="false" placeholder="질문으로 찾기" />
              <ul id="cmp-b-list" className="combo-list" role="listbox" aria-label="실행 B 후보" hidden></ul>
            </div>
            <input id="cmp-run-b" type="hidden" />
          </div>
          <button id="cmp-run-btn" onClick={handleCmpRunBtnClick} type="button" className="btn btn-primary">비교</button>
        </div>
        <p id="cmp-status" className="status-text" role="status"></p>
        <div id="cmp-grid" className="cmp-wrap" hidden>
          <div className="table-wrap">
            <table id="cmp-table" className="data-table compare-table"></table>
          </div>
          <div id="cmp-sections" className="cmp-rows"></div>
        </div>
      </div>
    </section>
  );
}
