import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

import { FeedbackProvider, useToast } from "./components/feedback.jsx";
import { PreviewProvider } from "./components/previews.jsx";
import { StageSettingsProvider } from "./components/StageSettings.jsx";
import { LabHistory } from "./screens/labs/LabHistory.jsx";
import { Tooltip } from "./components/Tooltip.jsx";
import { AccessDialog } from "./screens/AccessDialog.jsx";
import { Artifacts } from "./screens/Artifacts.jsx";
import { Chunking } from "./screens/Chunking.jsx";
import { Embedding } from "./screens/Embedding.jsx";
import { Experiments } from "./screens/Experiments.jsx";
import { Home } from "./screens/Home.jsx";
import { Pdf } from "./screens/Pdf.jsx";
import { Playground } from "./screens/Playground.jsx";
import { Retrieval } from "./screens/Retrieval.jsx";
import { Traces } from "./screens/Traces.jsx";
import { Workbench } from "./screens/workbench/Workbench.jsx";
import { api, session, useOpenAIKey, useSession } from "./lib/api.js";
import { jobProgress, onJobFinished, pollJobs, useJobs } from "./lib/jobs.js";
import { JOB_KIND_LABELS, statusLabel } from "./lib/labels.js";
import { useRoute } from "./lib/router.js";
import { applyTheme, savedTheme } from "./lib/theme.js";

const NAV = [
  { label: "실행", links: [["home", "개요"], ["rag-work", "단계별 RAG 작업"], ["playground", "질의 실행"],
    ["traces", "Trace"], ["experiments", "실험"]] },
  { label: "데이터", links: [["pdf", "PDF 분석"], ["chunking", "청킹"], ["embedding", "임베딩"], ["retrieval", "검색"]] },
];

const SCREENS = { home: Home, "rag-work": Workbench, playground: Playground, traces: Traces, experiments: Experiments,
  artifacts: Artifacts, pdf: Pdf, chunking: Chunking, embedding: Embedding, retrieval: Retrieval };

const AUTH_ERRORS = {
  failed: "Google 로그인 응답을 확인하지 못했습니다. 다시 시도하세요.",
  denied: "이 Google 계정에는 접근 권한이 없습니다.",
  unavailable: "Google 로그인에 연결하지 못했습니다.",
};

function JobBadge() {
  const { active } = useJobs();
  if (!active.length) return null;
  const running = active.find((j) => j.status === "running");
  const progress = running ? jobProgress(running.progress) : null;
  const tip = active.map((j) => `${JOB_KIND_LABELS[j.kind] || j.kind} · ${statusLabel(j.status)}${j.progress ? ` · ${j.progress}` : ""}`).join("\n");
  return (
    <a className="job-badge" href="#home" data-tip={tip}>
      <span className="job-spinner" aria-hidden="true" />
      <span>작업 {active.length}건 진행 중{progress ? ` · ${progress.done}/${progress.total}` : ""}</span>
    </a>
  );
}

function StatusPill({ label, ready, warn = false }) {
  const dot = ["status-dot", ready ? "ready" : "", warn ? "warn" : ""].filter(Boolean).join(" ");
  return (
    <span className="key-state" aria-label={label} data-tip={label}>
      <span className={dot} aria-hidden="true" /><span>{label}</span>
    </span>
  );
}

function Sidebar({ active, onAccess }) {
  const sess = useSession();
  const key = useOpenAIKey();
  const openai = key ? "OpenAI 키 있음 (이 탭)" : sess.server_openai ? "OpenAI 서버 키 사용" : "OpenAI 키 없음";
  return (
    <aside className="sidebar">
      <a className="brand" href="#home">
        <strong>Brother RAG Lab</strong>
        <span>프린터 매뉴얼 검색 실험</span>
      </a>
      <nav className="main-nav" aria-label="작업 공간">
        {NAV.map(({ label, links }) => (
          <div key={label} className="nav-block" role="group" aria-label={label}>
            <span className="nav-group" aria-hidden="true">{label}</span>
            {links.map(([view, text]) => (
              <a key={view} href={`#${view}`} aria-current={active === view ? "page" : undefined}>{text}</a>
            ))}
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        <JobBadge />
        {sess.authentication_required && (
          <StatusPill label={sess.google_user ? "Google 로그인 연결됨" : "Google 로그인 필요"}
                      ready={Boolean(sess.google_user)} warn={!sess.google_user} />
        )}
        <StatusPill label={openai} ready={Boolean(key || sess.server_openai)} />
        <button type="button" className="btn btn-quiet btn-sm" onClick={onAccess}>접속 설정</button>
      </div>
    </aside>
  );
}

function App() {
  const { view } = useRoute();
  const sess = useSession();
  const toast = useToast();
  const [accessOpen, setAccessOpen] = useState(false);
  // 한 번 연 화면은 숨겨 두기만 한다 → 다른 화면에 다녀와도 입력·결과가 그대로 남는다
  const [visited, setVisited] = useState(() => new Set([view]));
  if (!visited.has(view)) setVisited(new Set([...visited, view]));
  const [authError, setAuthError] = useState(null);
  const main = useRef(null);
  const allowed = sess.loaded && !(sess.authentication_required && !sess.google_user);

  useEffect(() => {
    applyTheme(savedTheme());
    onJobFinished(toast);
    api("/session").then((data) => {
      session.set({ ...data, loaded: true });
      const url = new URL(location.href);
      const failure = url.searchParams.get("auth");
      if (data.google_enabled && failure) {
        setAuthError(AUTH_ERRORS[failure] || AUTH_ERRORS.failed);
        url.searchParams.delete("auth");
        history.replaceState(null, "", url);
      }
      if (failure || (data.authentication_required && !data.google_user)) setAccessOpen(true);
    }).catch(() => session.set((s) => ({ ...s, loaded: true })));
  }, [toast]);

  useEffect(() => {
    if (allowed) pollJobs();
    else if (sess.loaded) setAccessOpen(true);
  }, [allowed, sess.loaded]);

  useEffect(() => {
    if (allowed) main.current?.querySelector("[data-screen-active] h1")?.focus({ preventScroll: true });
  }, [allowed, view]);

  return (
    <>
      <a className="skip-link" href="#main-content" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>
        본문으로 건너뛰기
      </a>
      <div className="app">
        <Sidebar active={allowed ? view : null} onAccess={() => setAccessOpen(true)} />
        <div className="main-col">
          <main id="main-content" ref={main} className="workspace-shell" tabIndex={-1}>
            {allowed && [...visited].map((name) => {
              const Screen = SCREENS[name];
              return <div key={name} hidden={name !== view} data-screen-active={name === view ? "" : undefined}><Screen active={name === view} onAccess={() => setAccessOpen(true)} /></div>;
            })}
          </main>
        </div>
      </div>
      {allowed && <LabHistory />}
      <AccessDialog open={accessOpen} onClose={() => setAccessOpen(false)} authError={authError} />
    </>
  );
}

createRoot(document.getElementById("app-root")).render(
  <FeedbackProvider>
    <PreviewProvider>
      <StageSettingsProvider>
        <App />
      </StageSettingsProvider>
      <Tooltip />
    </PreviewProvider>
  </FeedbackProvider>,
);
