import { handleCacheClearAllClick, handleHomeRefreshClick, renderHomeExperimentChart } from "../features/overview.js";
import { openBuildDialog } from "../features/playground.js";

export function Home({ hidden }) {
  return (
    <section id="view-home" className="view-section is-loading" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">개요</h1>
        <div className="actions">
          <button id="home-open-build" onClick={openBuildDialog} type="button" className="btn">인덱스 빌드…</button>
          <button id="home-refresh" onClick={handleHomeRefreshClick} type="button" className="btn">새로고침</button>
        </div>
      </header>

      <p id="home-status" className="status-text" role="status"></p>

      <dl className="stat-row" aria-label="저장소 현황">
        <div><dt>PDF 문서</dt><dd id="kpi-documents">–</dd></div>
        <div><dt>인덱스 버전</dt><dd id="kpi-indexes">–</dd></div>
        <div><dt>실험</dt><dd id="kpi-experiments">–</dd></div>
        <div><dt>질문 실행</dt><dd id="kpi-runs">–</dd></div>
      </dl>

      <section className="block" aria-label="파이프라인 상태">
        <div className="block-head">
          <h2>파이프라인</h2>
          <span id="home-latest-run-label" className="mono small faint"></span>
        </div>
        <div className="pipeline" id="home-pipeline-grid">
          <span className="pipe-group pipe-group-offline">오프라인</span>
          <span className="pipe-group pipe-group-online">온라인 · 최근 실행</span>
          <a href="#pdf" className="pipe-node" id="home-node-pdf">
            <span className="pipe-step">1</span>
            <strong>PDF 처리</strong>
            <span className="pipe-meta" id="home-node-pdf-meta">–</span>
          </a>
          <a href="#playground" className="pipe-node" id="home-node-index">
            <span className="pipe-step">2</span>
            <strong>인덱스</strong>
            <span className="pipe-meta" id="home-node-index-meta">–</span>
          </a>
          <a href="#playground" className="pipe-node" id="home-node-retrieval">
            <span className="pipe-step">3</span>
            <strong>검색</strong>
            <span className="pipe-meta" id="home-node-retrieval-meta">–</span>
          </a>
          <a href="#playground" className="pipe-node" id="home-node-generation">
            <span className="pipe-step">4</span>
            <strong>답변 생성</strong>
            <span className="pipe-meta" id="home-node-generation-meta">–</span>
          </a>
          <a href="#traces" className="pipe-node" id="home-node-validation">
            <span className="pipe-step">5</span>
            <strong>인용 검증</strong>
            <span className="pipe-meta" id="home-node-validation-meta">–</span>
          </a>
        </div>
      </section>

      <div className="overview-grid">
        <section className="block" aria-label="최근 질문 실행">
          <div className="block-head">
            <h2>직접 실행한 질의 · 소요 시간</h2>
            <a href="#traces" className="small">Trace 전체</a>
          </div>
          <div id="home-runs-chart" className="chart"></div>
          <div id="home-runs-caption" className="chart-caption" aria-hidden="true"><span>← 이전 실행</span><span>막대를 누르면 Trace가 열립니다</span><span>최근 →</span></div>
          <p id="home-runs-empty" className="empty" hidden>아직 실행 기록이 없습니다. 질의 실행 화면에서 질문을 보내 보세요.</p>
          <ul id="home-runs-list" className="rows compact"></ul>
        </section>

        <div className="form-stack">
          <section className="block" aria-label="실험 성능">
            <div className="block-head">
              <h2>실험별 검색 성능</h2>
              <label className="inline-label small">데이터셋
                <select id="home-exp-dataset" onChange={renderHomeExperimentChart}></select>
              </label>
            </div>
            <div id="home-exp-legend" className="legend">
              <span><i></i>Hit@5</span><span><i className="b"></i>MRR@10</span>
              <span className="faint">Hit@5 높은 순 상위 8개 · 같은 데이터셋끼리만 비교</span>
            </div>
            <div id="home-exp-chart" className="hbars"></div>
          </section>

          <section className="block" aria-label="작업 큐">
            <div className="block-head">
              <h2>작업 큐</h2>
              <span id="home-jobs-count" className="mono small faint"></span>
            </div>
            <div id="home-jobs-summary" className="form-stack"></div>
            <p id="home-jobs-empty" className="empty" hidden>대기 중인 작업이 없습니다.</p>
            <ul id="home-jobs-list" className="rows compact"></ul>
          </section>

          <section className="block" aria-label="캐시">
            <div className="block-head">
              <h2>캐시</h2>
              <button id="cache-clear-all" onClick={handleCacheClearAllClick} type="button" className="btn btn-quiet btn-sm">모두 비우기</button>
            </div>
            <p id="cache-total" className="small faint"></p>
            <ul id="cache-list" className="rows compact"></ul>
          </section>
        </div>
      </div>
    </section>
  );
}
