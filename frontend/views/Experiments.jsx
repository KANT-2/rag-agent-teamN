import { handleExpCloneClick, handleExpCompareSelectChange, handleExpFilterSubmit, handleExpMoreClick, handleExpRefreshClick, handleExpResultFilterChange, handleExpResultsMoreClick, handleExpSearchInput, handleExpToggleCreateClick, handleExpToggleDatasetClick, renderExperimentList, sortExperimentResults } from "../features/experiments.js";

export function Experiments({ hidden }) {
  return (
    <section id="view-experiments" className="view-section is-loading" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">실험</h1>
        <div className="actions">
          <a href="#rag-work" className="btn">단계별 RAG 작업</a>
          <button id="exp-refresh" onClick={handleExpRefreshClick} type="button" className="btn btn-quiet">새로고침</button>
          <button id="exp-toggle-dataset" onClick={handleExpToggleDatasetClick} type="button" className="btn">새 데이터셋 실험</button>
          <button id="exp-toggle-create" onClick={handleExpToggleCreateClick} type="button" className="btn btn-primary">새 비교 실험</button>
        </div>
      </header>

      <p id="exp-status" className="status-text" role="status"></p>

      <div className="split">
        <section className="list-pane" aria-label="실험 목록">
          <form id="exp-filter" onSubmit={handleExpFilterSubmit} className="filter keep" role="search">
            <label htmlFor="exp-search" className="sr-only">실험 찾기</label>
            <input id="exp-search" onInput={handleExpSearchInput} type="search" placeholder="이름·담당자·데이터셋으로 찾기" />
            <div className="filter-row">
              <label htmlFor="exp-sort" className="sr-only">정렬</label>
              <select id="exp-sort" onChange={renderExperimentList}>
                <option value="recent">최신순</option>
                <option value="hit5">Hit@5 높은 순</option>
                <option value="name">이름순</option>
              </select>
              <label htmlFor="exp-dataset-filter" className="sr-only">데이터셋</label>
              <select id="exp-dataset-filter" onChange={renderExperimentList}><option value="">모든 데이터셋</option></select>
            </div>
          </form>
          <p id="exp-list-count" className="small faint list-count"></p>
          <ul id="exp-list" className="file-list"></ul>
          <button id="exp-more" onClick={handleExpMoreClick} type="button" className="btn btn-quiet btn-sm more-btn" hidden>더 보기</button>
          <h2 className="sub-label list-sub">작업 큐</h2>
          <ul id="exp-jobs-list" className="rows compact"></ul>
        </section>

        <section className="detail-pane">
          <div className="detail-head with-aside">
            <div>
              <h2 id="exp-detail-title" tabIndex="-1">실험을 고르세요</h2>
              <p id="exp-detail-meta" className="small faint"></p>
            </div>
            <div className="actions">
              <button id="exp-clone-btn" onClick={handleExpCloneClick} type="button" className="btn btn-sm" hidden>이 설정으로 복제</button>
              <label className="inline-label">비교
                <select id="exp-compare-select" onChange={handleExpCompareSelectChange}><option value="">없음</option></select>
              </label>
            </div>
          </div>
          <p id="exp-detail-status" className="status-text" role="status"></p>
          <div id="exp-summary-grid" className="form-stack" hidden>
            <dl id="exp-facts" className="facts"></dl>
            <div className="two-col">
              <div className="form-stack">
                <div className="block-head">
                  <h3>검색·답변 지표</h3>
                  <div id="exp-legend" className="legend"></div>
                </div>
                <div id="exp-metrics" className="hbars"></div>
              </div>
              <div className="form-stack">
                <div className="block-head"><h3>지연 시간</h3></div>
                <div id="exp-latency" className="hbars"></div>
              </div>
            </div>
            <div id="exp-cache-summary" className="form-stack" hidden></div>
          </div>
          <section id="exp-paired-answers" className="block" aria-labelledby="exp-paired-title" hidden>
            <div className="block-head">
              <h3 id="exp-paired-title">질문별 답변 비교</h3>
              <button id="exp-continue-comparison" className="btn btn-sm" type="button" hidden>이어서 실행</button>
            </div>
            <p id="exp-paired-status" className="small faint"></p>
            <ol id="exp-paired-questions" className="rows"></ol>
          </section>
          <div id="exp-results-wrap" hidden>
            <div className="block-head">
              <h3 className="sub-label">문항별 결과</h3>
              <div className="result-tools">
                <label className="inline-label small">보기
                  <select id="exp-result-filter" onChange={handleExpResultFilterChange}>
                    <option value="">전체</option>
                    <option value="miss">정답 못 찾음 (10위 밖)</option>
                    <option value="citation">인용 문제</option>
                    <option value="unjudged">미판정</option>
                    <option value="wrong">오답</option>
                    <option value="right">정답</option>
                  </select>
                </label>
                <span id="exp-result-count" className="small faint"></span>
              </div>
            </div>
            <div className="table-wrap results-scroll" tabIndex="0" aria-label="문항별 결과 표">
              <table className="data-table results-table">
                <thead>
                  <tr>
                    <th className="num" aria-sort="ascending"><button type="button" className="sort-btn" onClick={sortExperimentResults} data-sort="idx">#</button></th>
                    <th>질문</th>
                    <th className="num"><button type="button" className="sort-btn" onClick={sortExperimentResults} data-sort="rank">정답 순위</button></th>
                    <th><button type="button" className="sort-btn" onClick={sortExperimentResults} data-sort="validation">인용</button></th>
                    <th className="num"><button type="button" className="sort-btn" onClick={sortExperimentResults} data-sort="latency">지연</button></th>
                    <th><button type="button" className="sort-btn" onClick={sortExperimentResults} data-sort="judge">판정</button></th>
                  </tr>
                </thead>
                <tbody id="exp-results-tbody"></tbody>
              </table>
            </div>
            <button id="exp-results-more" onClick={handleExpResultsMoreClick} type="button" className="btn btn-quiet btn-sm more-btn" hidden>더 보기</button>
          </div>
        </section>
      </div>
    </section>
  );
}
