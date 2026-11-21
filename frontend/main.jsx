import { handleToastCloseClick } from "./features/browser.js";

import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import { initializeBrowser, loadBrowserRoute, parseHash, showAccessPanel } from "./features/browser.js";
import { Workbench } from "./features/Workbench.jsx";
import { Artifacts } from "./views/Artifacts.jsx";
import { Chunking } from "./views/Chunking.jsx";
import { Dialogs } from "./views/Dialogs.jsx";
import { Embedding } from "./views/Embedding.jsx";
import { Experiments } from "./views/Experiments.jsx";
import { Home } from "./views/Home.jsx";
import { Pdf } from "./views/Pdf.jsx";
import { Playground } from "./views/Playground.jsx";
import { Retrieval } from "./views/Retrieval.jsx";
import { Traces } from "./views/Traces.jsx";

const nav = [
  { label: "실행", links: [["home", "개요"], ["rag-work", "단계별 RAG 작업"], ["playground", "질의 실행"],
    ["traces", "Trace"], ["experiments", "실험"]] },
  { label: "데이터", links: [["pdf", "PDF 분석"], ["chunking", "청킹"], ["embedding", "임베딩"], ["retrieval", "검색"]] },
];

const views = { home: Home, playground: Playground, traces: Traces, experiments: Experiments, artifacts: Artifacts,
  pdf: Pdf, chunking: Chunking, embedding: Embedding, retrieval: Retrieval };

function subscribeRoute(listener) {
  window.addEventListener("hashchange", listener);
  return () => window.removeEventListener("hashchange", listener);
}

function Sidebar({ active }) {
  return (
    <aside className="sidebar">
      <a className="brand" href="#home">
        <strong>Brother RAG Lab</strong>
        <span>프린터 매뉴얼 검색 실험</span>
      </a>
      <nav className="main-nav" aria-label="작업 공간">
        {nav.map(({ label, links }) => (
          <div key={label} className="nav-block" role="group" aria-label={label}>
            <span className="nav-group" aria-hidden="true">{label}</span>
            {links.map(([view, text]) => <a key={view} href={`#${view}`} aria-current={active === view ? "page" : undefined}>{text}</a>)}
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        <a id="job-badge" className="job-badge" href="#home" hidden>
          <span className="job-spinner" aria-hidden="true" /><span id="job-badge-text" />
        </a>
        <span className="key-state" id="auth-pill" aria-label="Google 로그인 상태" data-tip="Google 로그인 상태" hidden>
          <span className="status-dot" id="auth-dot" aria-hidden="true" /><span id="auth-pill-text" />
        </span>
        <span className="key-state" id="openai-pill" aria-label="OpenAI 키 없음" data-tip="OpenAI 키 없음">
          <span className="status-dot" id="openai-dot" aria-hidden="true" /><span id="openai-pill-text">OpenAI 키 없음</span>
        </span>
        <button id="access-button" type="button" className="btn btn-quiet btn-sm" onClick={showAccessPanel}>접속 설정</button>
      </div>
    </aside>
  );
}

function App() {
  const route = useSyncExternalStore(subscribeRoute, () => location.hash);
  const { view, params } = parseHash();
  const [access, setAccess] = useState(null);

  useLayoutEffect(() => {
    const deny = () => setAccess(false);
    window.addEventListener("session-expired", deny);
    initializeBrowser().then(setAccess);
    return () => window.removeEventListener("session-expired", deny);
  }, []);

  useEffect(() => {
    if (access && view !== "rag-work") loadBrowserRoute(view, params);
  }, [access, route]);

  useEffect(() => {
    if (access) document.getElementById(`view-${view}`)?.querySelector("h1")?.focus({ preventScroll: true });
  }, [access, view]);

  return (
    <>
      <a className="skip-link" href="#main-content" onClick={(event) => {
        event.preventDefault();
        document.getElementById("main-content").focus();
      }}>본문으로 건너뛰기</a>
      <div className="app">
        <Sidebar active={access ? view : null} />
        <div className="main-col">
          <main id="main-content" className="workspace-shell" tabIndex={-1}>
            <Workbench hidden={!access || view !== "rag-work"} enabled={access} params={params} />
            {Object.entries(views).map(([name, Screen]) => <Screen key={name} hidden={!access || name !== view} />)}
          </main>
        </div>
      </div>
      <div id="toast" className="toast" role="status" aria-live="polite" hidden>
        <span id="toast-text" />
        <button id="toast-close" onClick={handleToastCloseClick} type="button" className="btn btn-quiet btn-sm" aria-label="알림 닫기">×</button>
      </div>
      <Dialogs />
    </>
  );
}

createRoot(document.getElementById("app-root")).render(<App />);
