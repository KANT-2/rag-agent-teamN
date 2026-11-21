import { clearEmbeddingSearch, handleEmbedFormSubmit, handleEmbedModelChange, handleEmbedModelFocus, handleEmbedProviderChange, openStageSetting, renderEmbeddingParameters, searchFromEmbedding } from "../features/data.js";
import { openKeySettings } from "../features/browser.js";

import { openLabHistory } from "../features/LabHistory.jsx";

export function Embedding({ hidden }) {
  return (
    <section id="view-embedding" className="view-section" hidden={hidden}>
      <header className="page-head">
        <h1 tabIndex="-1">임베딩</h1>
        <button type="button" className="btn" data-lab-history="embedding" onClick={() => openLabHistory("embedding")} aria-haspopup="dialog">이전 실행</button>
      </header>
      <section id="lab-embedding" className="lab-pane">
        <header className="lab-intro">
          <h2>어떤 청크가 질문과 가장 가까운지 비교</h2>
          <p>질문과 청크를 벡터로 바꿔 가까운 순서를 비교합니다. 청킹 화면에서 가져온 조각이 있으면 같은 모델로 문서 전체를 검색할 수 있습니다.</p>
        </header>
        <form id="embed-form" onInput={clearEmbeddingSearch} onSubmit={handleEmbedFormSubmit} className="form-stack keep">
          <div className="inline-form toolbar">
            <label>공급자
              <select id="embed-provider" onChange={handleEmbedProviderChange}>
                <option value="sentence_transformers">로컬 모델 (sentence_transformers)</option>
                <option value="hash">해시 · 테스트용, 의미 없음 (hash)</option>
                <option value="openai">OpenAI API (openai)</option>
              </select>
            </label>
            <label className="grow">모델
              <select id="embed-model" onChange={handleEmbedModelChange} onFocus={handleEmbedModelFocus}></select>
            </label>
            <label id="embed-custom-label" className="grow" hidden>모델 이름 직접 입력
              <input id="embed-custom-model" onInput={renderEmbeddingParameters} type="text" autoComplete="off" />
            </label>
            <button type="submit" className="btn btn-primary">비교하기</button>
            <button type="button" className="btn" data-save-stage="embed" onClick={() => openStageSetting("embed")}>임베딩 설정 저장</button>
          </div>
          <p id="embed-openai-note" className="field-note warn" hidden>이 탭에 OpenAI 키가 없습니다. 서버에 키가 없으면 계산이 실패합니다. <button type="button" className="link-btn" data-open-access onClick={openKeySettings}>키 입력</button></p>
          <p id="embed-model-note" className="field-note" role="status" hidden></p>
          <p id="embed-hash-note" className="field-note" hidden>해시는 글자가 얼마나 겹치는지 확인하는 테스트용입니다.</p>
          <div id="embed-parameters"></div>
          <label className="field"><span>비교 기준 질문 <span className="faint">· 선택</span></span>
            <input id="embed-query" type="text" maxLength="4000" placeholder="토너 카트리지는 어떻게 교체하나요?" />
          </label>
          <div id="embed-selected" hidden></div>
          <label className="field"><span>직접 입력할 비교 텍스트 <span className="faint">· 한 줄에 하나</span></span>
            <textarea id="embed-texts" rows="3" placeholder="토너 카트리지를 교체하는 절차&#10;무선 네트워크에 연결하는 절차"></textarea>
          </label>
        </form>
        <p id="embed-status" className="status-text" role="status"></p>
        <section id="embed-result" className="block" hidden>
          <div className="block-head">
            <h2 id="embed-result-title">텍스트 간 코사인 유사도</h2>
            <span id="embed-meta" className="mono small faint"></span>
          </div>
          <ol id="embed-ranking" className="rows" hidden></ol>
          <details id="embed-pairwise" className="details-block" open>
            <summary>텍스트끼리 비교</summary>
            <div className="table-wrap"><table id="embed-matrix" className="data-table matrix"></table></div>
          </details>
          <details className="details-block">
            <summary>벡터 앞 8차원</summary>
            <pre id="embed-vectors" className="code-box"></pre>
          </details>
        </section>
        <section id="embed-live" className="block" hidden aria-labelledby="embed-live-title">
          <h2 id="embed-live-title">이 설정으로 실제 검색</h2>
          <p id="embed-live-settings" className="small faint"></p>
          <p id="embed-live-scope" className="field-note"></p>
          <div className="actions">
            <button id="embed-live-run" onClick={searchFromEmbedding} type="button" className="btn btn-primary">색인에서 검색</button>
            <button id="embed-live-artifact" type="button" className="btn" aria-haspopup="dialog" hidden>검색 산출물 보기</button>
            <a id="embed-live-answer" className="btn" hidden>같은 질문으로 답변하기</a>
          </div>
          <p id="embed-live-status" className="status-text" role="status"></p>
          <p id="embed-live-summary" className="small faint" hidden></p>
        </section>
      </section>
    </section>
  );
}
