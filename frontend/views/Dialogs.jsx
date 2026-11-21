import { applyPlaygroundPipeline, handlePgAdvResetClick, handlePgCiteOpenPdfClick, handlePgCloseBuildClick, handlePgCloseCiteClick, submitIndexBuild } from "../features/playground.js";
import { handleArtifactPreviewClose, handleArtifactPreviewDownloadClick, handleArtifactPreviewRowFormSubmit } from "../features/artifacts.js";
import { handleCloseAccessClick, handleForgetOpenaiClick, handleGoogleLogoutClick, handleOpenaiFormSubmit, handleOpenaiModelRefreshClick, handleThemeChange } from "../features/browser.js";
import { loadDatasetExperimentConfig, positionComparisonSettingOptions, submitComparison, submitDatasetExperiment } from "../features/experiments.js";
import { saveFormPreference } from "../features/overview.js";
import { saveStageSetting } from "../features/data.js";

import { LabHistory } from "../features/LabHistory.jsx";

function Dialog({ children, ...props }) {
  return (
    <dialog {...props} onClick={(event) => {
      const dialog = event.currentTarget;
      if (event.target === dialog || event.target.closest("[data-close]")) dialog.close();
    }}>
      {children}
    </dialog>
  );
}

export function Dialogs() {
  return (
    <>
      <Dialog id="access" className="modal modal-sm" aria-labelledby="access-title">
        <header className="modal-head">
          <h2 id="access-title">접속 설정</h2>
          <button id="close-access" onClick={handleCloseAccessClick} type="button" className="btn btn-quiet btn-sm" aria-label="닫기">×</button>
        </header>
        <div className="modal-body">
          <section id="google-auth-card" className="modal-section" hidden>
            <h3>Google 로그인</h3>
            <div className="query-bar">
              <a id="google-login" className="btn btn-primary" href="/api/auth/google/login">Google로 로그인</a>
              <button id="google-logout" onClick={handleGoogleLogoutClick} type="button" className="btn btn-quiet" hidden>로그아웃</button>
            </div>
            <p id="google-auth-status" className="status-text" role="status"></p>
          </section>
          <section className="modal-section">
            <h3>OpenAI API 키</h3>
            <p className="note">모델 목록 조회와 질의·임베딩·검색에 씁니다. 키는 이 탭에 저장됩니다.</p>
            <form id="openai-form" onSubmit={handleOpenaiFormSubmit} className="query-bar">
              <label htmlFor="openai-key" className="sr-only">OpenAI API 키</label>
              <input id="openai-key" type="password" placeholder="sk-…" autoComplete="off" />
              <button type="submit" className="btn btn-primary">저장</button>
              <button id="forget-openai" onClick={handleForgetOpenaiClick} type="button" className="btn btn-quiet">지우기</button>
            </form>
            <p id="openai-status" className="status-text" role="status"></p>
          </section>
          <section className="modal-section">
            <h3>OpenAI 모델 목록</h3>
            <p className="note">현재 API 키의 목록을 24시간 동안 재사용합니다.</p>
            <div className="actions">
              <button id="openai-model-refresh" onClick={handleOpenaiModelRefreshClick} type="button" className="btn">모델 목록 갱신</button>
            </div>
            <p id="openai-model-cache-status" className="status-text" role="status"></p>
          </section>
          <section className="modal-section">
            <h3>화면 테마</h3>
            <label className="field">색상 모드
              <select id="theme-select" onChange={handleThemeChange} defaultValue="system">
                <option value="system">시스템 설정 따르기</option>
                <option value="light">라이트</option>
                <option value="dark">다크</option>
              </select>
            </label>
          </section>
        </div>
      </Dialog>

      <Dialog id="confirm-dialog" className="modal modal-sm" aria-labelledby="confirm-title">
        <header className="modal-head">
          <h2 id="confirm-title">확인</h2>
          <button type="button" className="btn btn-quiet btn-sm" aria-label="닫기" data-close>×</button>
        </header>
        <div className="modal-body">
          <p id="confirm-message"></p>
          <footer className="modal-foot">
            <button id="confirm-cancel" type="button" className="btn btn-quiet" data-close>취소</button>
            <button id="confirm-ok" type="button" className="btn btn-primary">확인</button>
          </footer>
        </div>
      </Dialog>

      <Dialog id="exp-dataset-panel" className="modal modal-sm" aria-labelledby="exp-dataset-title">
        <header className="modal-head">
          <h2 id="exp-dataset-title">새 데이터셋 실험</h2>
          <button type="button" className="btn btn-quiet btn-sm" aria-label="닫기" data-close>×</button>
        </header>
        <form id="exp-dataset-form" onSubmit={submitDatasetExperiment} className="modal-body">
          <div className="field-grid">
            <label className="field span-2">실험 이름 <input id="exp-ds-name" type="text" required placeholder="예: hybrid-rerank-v1" /></label>
            <label className="field">데이터셋 <select id="exp-ds-dataset" required></select></label>
            <label className="field">담당자 <input id="exp-ds-owner" type="text" defaultValue="web" required /></label>
            <label className="field span-2">기준 실험 (설정 복제)
              <select id="exp-ds-parent" onChange={loadDatasetExperimentConfig}>
                <option value="">기본 설정 (baseline)</option>
              </select>
            </label>
            <label className="field">검색 방식
              <select id="exp-ds-method">
                <option value="custom">기준 설정의 검색 방식</option>
                <option value="dense">벡터 (Dense)</option>
                <option value="bm25">BM25</option>
                <option value="hybrid">하이브리드 (RRF)</option>
              </select>
            </label>
            <label className="field">Top-K <input id="exp-ds-topk" type="number" min="1" max="500" defaultValue="10" required /></label>
            <label className="field">반복 횟수 <input id="exp-ds-repeats" type="number" min="1" max="10" defaultValue="1" required /></label>
            <div className="field align-end">
              <label className="checkbox-label"><input id="exp-ds-model-filter" type="checkbox" defaultChecked /> 모델명 필터</label>
              <label className="checkbox-label"><input id="exp-ds-rerank" type="checkbox" /> Rerank</label>
              <label className="checkbox-label"><input id="exp-ds-generate" type="checkbox" /> 답변 생성 포함</label>
            </div>
            <label className="field span-2">목적 <input id="exp-ds-purpose" type="text" placeholder="선택" /></label>
            <label className="field span-2">가설 <input id="exp-ds-hypothesis" type="text" placeholder="선택" /></label>
          </div>
          <p id="exp-dataset-status" className="status-text" role="status"></p>
          <footer className="modal-foot">
            <button type="button" className="btn btn-quiet" data-close>취소</button>
            <button id="exp-ds-submit" type="submit" className="btn btn-primary">대기열에 추가</button>
          </footer>
        </form>
      </Dialog>

      <Dialog id="pg-build-panel" className="modal modal-lg" aria-labelledby="pg-build-title">
        <header className="modal-head">
          <h2 id="pg-build-title">새 인덱스 빌드</h2>
          <button id="pg-close-build" onClick={handlePgCloseBuildClick} type="button" className="btn btn-quiet btn-sm" aria-label="닫기">×</button>
        </header>
        <form id="pg-build-form" onChange={saveFormPreference} onSubmit={submitIndexBuild} className="modal-body" noValidate>
          <div className="pe-toolbar">
            <label>구조 프리셋 <select id="build-preset"></select></label>
            <span className="field-note">파싱 → 청킹 계층 → 인덱스(색인 텍스트·임베딩). 칸을 열어 기법을 고르고 순서·값을 바꿉니다.</span>
          </div>
          <div id="build-pipeline"></div>
          <details className="options">
            <summary>캐시 정책</summary>
            <div id="build-config" className="cfg-form"></div>
          </details>
          <p id="build-match" className="field-note"></p>
          <label className="field">요청자
            <input id="pg-b-user" type="text" defaultValue="web" />
          </label>
          <p className="note">빌드는 작업 큐에서 실행됩니다. 진행 상황은 개요의 작업 큐에서 볼 수 있습니다.</p>
          <p id="pg-build-status" className="status-text" role="status"></p>
          <footer className="modal-foot">
            <button type="button" className="btn btn-quiet" data-close>취소</button>
            <button type="submit" className="btn btn-primary">대기열에 추가</button>
          </footer>
        </form>
      </Dialog>

      <Dialog id="stage-save-panel" className="modal modal-sm" aria-labelledby="stage-save-title">
        <header className="modal-head">
          <h2 id="stage-save-title">설정 저장</h2>
          <button type="button" className="btn btn-quiet btn-sm" aria-label="닫기" data-close>×</button>
        </header>
        <form id="stage-save-form" onSubmit={saveStageSetting} className="modal-body">
          <p id="stage-save-summary" className="small faint"></p>
          <label className="field">설정 이름 <input id="stage-save-name" type="text" required /></label>
          <p id="stage-save-status" className="status-text" role="status"></p>
          <footer className="modal-foot">
            <button type="button" className="btn btn-quiet" data-close>취소</button>
            <button id="stage-save-submit" type="submit" className="btn btn-primary">저장</button>
          </footer>
        </form>
      </Dialog>

      <Dialog id="exp-comparison-panel" onScroll={positionComparisonSettingOptions} className="modal modal-lg" aria-labelledby="exp-comparison-title">
        <header className="modal-head">
          <h2 id="exp-comparison-title">새 비교 실험</h2>
          <button type="button" className="btn btn-quiet btn-sm" aria-label="닫기" data-close>×</button>
        </header>
        <form id="exp-comparison-form" onSubmit={submitComparison} className="modal-body">
          <label className="field">실험 이름 <input id="exp-comparison-name" type="text" placeholder="비우면 첫 질문을 이름으로 사용" /></label>
          <div id="exp-comparison-settings" className="form-stack"></div>
          <label className="field"><span>비교할 질문 <span className="faint">· 한 줄에 한 질문</span></span>
            <textarea id="exp-comparison-questions" rows="4" required placeholder="TS-05 오류가 뜨면 무엇을 확인하나요?"></textarea>
          </label>
          <p id="exp-comparison-status" className="status-text" role="status"></p>
          <footer className="modal-foot">
            <button type="button" className="btn btn-quiet" data-close>취소</button>
            <button id="exp-comparison-submit" type="submit" className="btn btn-primary">비교 실행</button>
          </footer>
        </form>
      </Dialog>

      <Dialog id="paired-answer-preview" className="modal modal-lg" aria-labelledby="paired-answer-title">
        <header className="modal-head">
          <h2 id="paired-answer-title">답변 비교</h2>
          <button id="paired-answer-close" type="button" className="btn btn-quiet btn-sm" aria-label="닫기" data-close>×</button>
        </header>
        <div className="modal-body">
          <p id="paired-answer-question"></p>
          <div id="paired-answer-columns" className="two-col"></div>
        </div>
      </Dialog>

      <Dialog id="pg-pipeline-panel" className="modal modal-lg" aria-labelledby="pg-pipeline-title">
        <header className="modal-head">
          <div>
            <h2 id="pg-pipeline-title">검색·생성 단계</h2>
            <p className="small faint">인덱스 부분(파싱·청킹·인덱스)은 고른 인덱스를 따릅니다. 바꾸려면 새 인덱스를 빌드하세요.</p>
          </div>
          <button type="button" className="btn btn-quiet btn-sm" data-close aria-label="닫기">×</button>
        </header>
        <div className="modal-body">
          <div id="pg-pipeline"></div>
          <p id="pg-pipeline-status" className="status-text" role="status"></p>
        </div>
        <footer className="modal-foot">
          <button id="pg-adv-reset" onClick={handlePgAdvResetClick} type="button" className="btn btn-quiet">기본값으로</button>
          <button type="button" className="btn btn-quiet" data-close>취소</button>
          <button id="pg-pipeline-apply" onClick={applyPlaygroundPipeline} type="button" className="btn btn-primary">적용</button>
        </footer>
      </Dialog>

      <Dialog id="pg-citation-preview" className="modal modal-lg" aria-labelledby="pg-cite-title">
        <header className="modal-head">
          <div>
            <h2 id="pg-cite-title">인용 근거</h2>
            <p id="pg-cite-meta" className="small faint"></p>
          </div>
          <div className="actions">
            <button id="pg-cite-open-pdf" onClick={handlePgCiteOpenPdfClick} type="button" className="btn btn-sm">PDF 분석 열기</button>
            <button id="pg-close-cite" onClick={handlePgCloseCiteClick} type="button" className="btn btn-quiet btn-sm" aria-label="닫기">×</button>
          </div>
        </header>
        <div className="modal-body">
          <blockquote id="pg-cite-passage" className="citation-passage"></blockquote>
          <p id="pg-cite-status" className="status-text" role="status"></p>
          <div className="pdf-split-view">
            <figure className="pdf-pane">
              <figcaption className="pane-label">PDF 페이지</figcaption>
              <img id="pg-cite-img" className="pdf-img" alt="PDF 원본 페이지" />
            </figure>
            <figure className="pdf-pane">
              <figcaption className="pane-label">추출 텍스트</figcaption>
              <pre id="pg-cite-text" className="code-box tall"></pre>
            </figure>
          </div>
        </div>
      </Dialog>

      <Dialog id="vector-preview" className="modal modal-lg" aria-labelledby="vector-preview-title">
        <header className="modal-head">
          <div>
            <h2 id="vector-preview-title">벡터 행</h2>
            <p id="vector-preview-index" className="mono small faint"></p>
          </div>
          <button id="vector-preview-close" type="button" className="btn btn-quiet btn-sm" aria-label="닫기" data-close>×</button>
        </header>
        <div className="modal-body">
          <p id="vector-preview-status" className="status-text" role="status"></p>
          <div id="vector-preview-data" className="vector-preview-data"></div>
        </div>
      </Dialog>

      <Dialog id="artifact-preview" onClose={handleArtifactPreviewClose} className="modal modal-lg" aria-labelledby="artifact-preview-title">
        <header className="modal-head">
          <div>
            <h2 id="artifact-preview-title">산출물</h2>
            <p id="artifact-preview-path" className="small faint"></p>
          </div>
          <div className="actions">
            <button id="artifact-preview-download" onClick={handleArtifactPreviewDownloadClick} type="button" className="btn btn-sm" hidden>다운로드</button>
            <button id="artifact-preview-close" type="button" className="btn btn-quiet btn-sm" aria-label="닫기" data-close>×</button>
          </div>
        </header>
        <div className="modal-body">
          <p id="artifact-preview-status" className="status-text" role="status"></p>
          <form id="artifact-preview-row-form" onSubmit={handleArtifactPreviewRowFormSubmit} className="inline-form row-form" hidden>
            <label htmlFor="artifact-preview-row">행</label>
            <input id="artifact-preview-row" type="number" min="1" step="1" required />
            <span id="artifact-preview-count" className="small faint"></span>
            <button type="submit" className="btn btn-sm">이동</button>
          </form>
          <div id="artifact-preview-content" className="artifact-preview-content"></div>
        </div>
      </Dialog>

      <Dialog id="pdf-figure-preview" className="modal modal-lg" aria-labelledby="pdf-figure-title">
        <header className="modal-head">
          <div>
            <h2 id="pdf-figure-title">PDF 그림</h2>
            <p id="pdf-figure-page" className="small faint"></p>
          </div>
          <button id="pdf-figure-close" type="button" className="btn btn-quiet btn-sm" aria-label="닫기" data-close>×</button>
        </header>
        <div className="modal-body">
          <img id="pdf-figure-image" className="pdf-figure-image" alt="PDF 추출 그림" />
        </div>
      </Dialog>
      <LabHistory />
      <datalist id="openai-generation-models"></datalist>
      <datalist id="openai-embedding-models"></datalist>
    </>
  );
}
