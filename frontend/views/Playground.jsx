import { addGoldPage, handlePgCancelClick, handlePgFormSubmit, handlePgGenerateChange, handlePgGoldPageKeydown, handlePgIndexChange, handlePgModeChange, handlePgModelFocus, handlePgOpenTraceBtnClick, handlePgRefreshMetaClick, openBuildDialog, openPlaygroundPipeline, syncPlaygroundModels } from "../features/playground.js";
import { openKeySettings } from "../features/browser.js";
import { openStageSetting } from "../features/data.js";
import { saveFormPreference } from "../features/overview.js";

export function Playground({ hidden }) {
  return (
    <section id="view-playground" className="view-section is-loading" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">질의 실행</h1>
        <div className="actions">
          <a href="#rag-work" className="btn">단계별 RAG 작업</a>
          <button id="pg-refresh-meta" onClick={handlePgRefreshMetaClick} type="button" className="btn btn-quiet">설정 다시 불러오기</button>
          <button id="pg-open-build" onClick={openBuildDialog} type="button" className="btn">인덱스 빌드…</button>
        </div>
      </header>

      <p id="pg-status" className="status-text" role="status"></p>
      <p id="pg-noindex" className="notice" hidden>
        <span id="pg-noindex-text">준비된 인덱스가 없습니다. 질의를 실행하려면 먼저 인덱스를 빌드하세요.</span>
        <button type="button" className="link-btn" data-open-build onClick={openBuildDialog}>인덱스 빌드…</button>
      </p>

      <div className="pg-layout">
        <div className="query-bar big pg-query keep">
          <label htmlFor="pg-question" className="sr-only">질문</label>
          <input id="pg-question" form="pg-form" type="text" placeholder="예: 토너 교체 방법" required />
          <button id="pg-submit" form="pg-form" type="submit" className="btn btn-primary">실행</button>
        </div>
        <details id="pg-settings-panel" className="pg-settings-panel" open>
          <summary>실행 설정</summary>
          <form id="pg-form" onChange={saveFormPreference} onSubmit={handlePgFormSubmit} className="pg-settings" aria-label="실행 설정" noValidate>
            <label>인덱스
              <select id="pg-index" onChange={handlePgIndexChange} required></select>
            </label>
            <p id="pg-index-note" className="field-note"></p>
            <label>검색 방식
              <select id="pg-method">
                <option value="dense">벡터 (Dense)</option>
                <option value="bm25">BM25</option>
                <option value="hybrid">하이브리드 (RRF)</option>
              </select>
            </label>
            <div className="pair">
              <label>Top-K
                <input id="pg-topk" type="number" min="1" max="500" defaultValue="10" />
              </label>
              <label>문맥 Top-K
                <input id="pg-ctx-topk" type="number" min="1" max="50" defaultValue="5" />
              </label>
            </div>
            <label className="checkbox-label"><input id="pg-model-filter" type="checkbox" defaultChecked /> 모델명 필터</label>
            <label className="checkbox-label"><input id="pg-rerank" type="checkbox" /> Rerank</label>
            <label className="checkbox-label"><input id="pg-cache" type="checkbox" defaultChecked /> 캐시 사용</label>

            <hr className="rule" />

            <label className="checkbox-label"><input id="pg-generate" onChange={handlePgGenerateChange} type="checkbox" defaultChecked /> 답변 생성</label>
            <fieldset id="pg-gen-fields" className="pg-gen-fields">
              <label>생성 모드
                <select id="pg-mode" onChange={handlePgModeChange}>
                  <option value="rag">검색한 문맥으로 답변 (rag)</option>
                  <option value="llm_only">검색 없이 답변 (llm_only)</option>
                  <option value="gold_context">지정한 쪽으로 답변 (gold_context)</option>
                </select>
              </label>
              <div id="pg-gold-wrap" className="gold-picker" hidden>
                <span className="field-label">답변에 쓸 쪽</span>
                <div className="gold-add">
                  <label htmlFor="pg-gold-doc" className="sr-only">문서</label>
                  <select id="pg-gold-doc"></select>
                  <label htmlFor="pg-gold-page" className="sr-only">PDF 쪽</label>
                  <input id="pg-gold-page" onKeyDown={handlePgGoldPageKeydown} type="number" min="1" placeholder="쪽" />
                  <button id="pg-gold-add" onClick={addGoldPage} type="button" className="btn btn-sm">추가</button>
                </div>
                <ul id="pg-gold-list" className="gold-list" aria-label="추가한 쪽"></ul>
              </div>
              <label>LLM
                <select id="pg-provider" onChange={syncPlaygroundModels}>
                  <option value="mock">Mock</option>
                  <option value="openai">OpenAI</option>
                </select>
              </label>
              <p id="pg-openai-note" className="field-note warn" hidden>이 탭에 OpenAI 키가 없습니다. 서버에 키가 없으면 실행이 실패합니다. <button type="button" className="link-btn" data-open-access onClick={openKeySettings}>키 입력</button></p>
              <label>모델명
                <input id="pg-model" onFocus={handlePgModelFocus} type="text" placeholder="서버 기본값" autoComplete="off" />
              </label>
              <p id="pg-model-note" className="field-note" hidden></p>
              <button type="button" className="btn btn-sm" data-save-stage="answer" onClick={() => openStageSetting("answer")}>답변 설정 저장</button>
            </fieldset>
            <label>실행자
              <input id="pg-user" type="text" defaultValue="web" />
            </label>
            <div className="adv-pipeline">
              <button id="pg-pipeline-open" onClick={openPlaygroundPipeline} type="button" className="btn btn-sm">검색·생성 단계 편집…</button>
              <p id="pg-quick-note" className="field-note">왼쪽 빠른 설정(방식·Top-K·Rerank·필터)이 마지막 검색 단계에 덮어쓰기됩니다.</p>
              <p id="pg-adv-summary" className="field-note"></p>
            </div>
          </form>
        </details>

        {/* 실행 결과 */}
        <div className="pg-main">
          <div id="pg-pending" className="pending keep" role="status" hidden>
            <span>실행 중 · <span id="pg-elapsed">0</span>초 지남</span>
            <span className="faint">첫 실행은 모델을 불러오느라 10~20초 걸릴 수 있습니다.</span>
            <button id="pg-cancel" onClick={handlePgCancelClick} type="button" className="btn btn-quiet btn-sm">취소</button>
          </div>

          <p id="pg-empty" className="empty">질문을 입력하고 실행하면 답변, 인용, 검색 결과, 단계별 시간이 여기에 나옵니다.</p>

          <div id="pg-result" className="result-stack" hidden>
            <section className="answer-section">
              <div className="block-head">
                <div id="pg-result-tags" className="meta-line"></div>
                <button id="pg-open-trace-btn" onClick={handlePgOpenTraceBtnClick} type="button" className="btn btn-sm">Trace 열기</button>
              </div>
              <pre id="pg-answer" className="answer-box"></pre>
              <div id="pg-validation-box" className="validation-strip"></div>
              <div id="pg-citations-list" className="citation-list"></div>
            </section>

            <div className="two-col wide-left">
              <section className="block">
                <div className="block-head">
                  <h2>검색 결과</h2>
                  <span className="mono small faint"><span id="pg-ret-count">0</span>건</span>
                </div>
                <ol id="pg-ret-list" className="rows"></ol>
              </section>
              <section className="block">
                <div className="block-head"><h2>단계별 시간</h2></div>
                <div id="pg-timings" className="waterfall"></div>
                <details className="details-block">
                  <summary>문맥 청크 <span className="faint">(<span id="pg-ctx-count">0</span>)</span></summary>
                  <pre id="pg-context-json" className="code-box"></pre>
                </details>
                <details className="details-block">
                  <summary>프롬프트</summary>
                  <pre id="pg-messages-json" className="code-box"></pre>
                </details>
              </section>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
