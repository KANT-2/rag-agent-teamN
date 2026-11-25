import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

import { FeedbackProvider, useToast } from "./components/feedback.jsx";
import { PreviewProvider } from "./components/previews.jsx";
import { StageSettingsProvider } from "./components/StageSettings.jsx";
import { Tooltip } from "./components/Tooltip.jsx";
import { ScreenTitleContext } from "./components/ui.jsx";
import { Artifacts } from "./screens/Artifacts.jsx";
import { Chunking } from "./screens/Chunking.jsx";
import { Embedding } from "./screens/Embedding.jsx";
import { Experiments } from "./screens/Experiments.jsx";
import { Home } from "./screens/Home.jsx";
import { Pdf } from "./screens/Pdf.jsx";
import { Retrieval } from "./screens/Retrieval.jsx";
import { Settings } from "./screens/Settings.jsx";
import { Submission } from "./screens/Submission.jsx";
import { Traces } from "./screens/Traces.jsx";
import { Workbench } from "./screens/workbench/Workbench.jsx";
import { api, session, useWorkingOpenAIKey, useSession } from "./lib/api.js";
import { jobProgress, onJobFinished, pollJobs, useJobs } from "./lib/jobs.js";
import { JOB_KIND_LABELS, statusLabel } from "./lib/labels.js";
import { href, navigate, useRoute } from "./lib/router.js";
import { setMemberNames } from "./lib/format.js";
import { applyTheme, savedTheme } from "./lib/theme.js";

/** 화면 목록 (주소 /이름). nav 가 있으면 사이드바 그 묶음에 label 로 보인다. */
const VIEWS = [
  { name: "home", Screen: Home, nav: "실행", label: "개요" },
  { name: "rag-work", Screen: Workbench, nav: "실행", label: "단계별 RAG 작업" },
  { name: "traces", Screen: Traces, nav: "실행", label: "Trace" },
  { name: "experiments", Screen: Experiments, nav: "실행", label: "실험" },
  { name: "submission", Screen: Submission, nav: "실행", label: "공식 제출" },
  { name: "pdf", Screen: Pdf, nav: "데이터", label: "PDF 분석" },
  { name: "chunking", Screen: Chunking, nav: "데이터", label: "청킹" },
  { name: "embedding", Screen: Embedding, nav: "데이터", label: "임베딩" },
  { name: "retrieval", Screen: Retrieval, nav: "데이터", label: "검색" },
  { name: "artifacts", Screen: Artifacts },
  { name: "settings", Screen: Settings },
];
const SCREENS = Object.fromEntries(VIEWS.map((item) => [item.name, item.Screen]));
const NAV = [...new Set(VIEWS.map((item) => item.nav).filter(Boolean))].map((label) => ({
  label, links: VIEWS.filter((item) => item.nav === label).map((item) => [item.name, item.label]),
}));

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
  const tip = active.map((j) => `${JOB_KIND_LABELS[j.kind] || j.kind} · ${statusLabel(j.status)}${j.progress?.message ? ` · ${j.progress.message}` : ""}`).join("\n");
  return (
    <a className="job-badge" href={href("home")} data-tip={tip}>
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

function Sidebar({ active }) {
  const sess = useSession();
  const key = useWorkingOpenAIKey();
  const personalKeySaved = sess.google_enabled && key;
  const openai = key ? "OpenAI 키 있음 (이 탭)" : sess.server_openai ? "OpenAI 서버 키 사용" : "OpenAI 키 없음";
  return (
    <aside className="sidebar">
      <a className="brand" href={href("home")}>
        <strong>Brother RAG Lab</strong>
        <span>프린터 매뉴얼 검색 실험</span>
      </a>
      <nav className="main-nav" aria-label="작업 공간">
        {NAV.map(({ label, links }) => (
          <div key={label} className="nav-block" role="group" aria-label={label}>
            <span className="nav-group" aria-hidden="true">{label}</span>
            {links.map(([view, text]) => (
              <a key={view} href={href(view)} aria-current={active === view ? "page" : undefined}>{text}</a>
            ))}
          </div>
        ))}
      </nav>
      <div className="sidebar-foot">
        <JobBadge />
        {sess.authentication_required && !sess.google_user && <StatusPill label="Google 로그인 필요" warn />}
        {!personalKeySaved && (
          <StatusPill label={openai} ready={Boolean(key || sess.server_openai)} />
        )}
        <a className="btn btn-quiet btn-sm sidebar-settings" href={href("settings")} aria-current={active === "settings" ? "page" : undefined}>설정</a>
      </div>
    </aside>
  );
}

/** 화면마다 제목(ScreenTitle) 요소를 기억하는 ref 콜백 */
function useScreenTitles() {
  const nodes = useRef(new Map());
  const callbacks = useRef(new Map());
  const refFor = (name) => {
    if (!callbacks.current.has(name)) {
      callbacks.current.set(name, (node) => { if (node) nodes.current.set(name, node); else nodes.current.delete(name); });
    }
    return callbacks.current.get(name);
  };
  return [nodes, refFor];
}

function App() {
  const { view } = useRoute();
  const sess = useSession();
  const toast = useToast();
  const [authError, setAuthError] = useState(null);
  const main = useRef(null);
  const [titles, titleRef] = useScreenTitles();
  const allowed = sess.loaded && !(sess.authentication_required && !sess.google_user);
  const screen = sess.loaded && !allowed ? "settings" : Object.hasOwn(SCREENS, view) ? view : "home";
  // 한 번 연 화면은 숨겨 두기만 한다 → 다른 화면에 다녀와도 입력·결과가 그대로 남는다
  const [visited, setVisited] = useState(() => new Set([screen]));
  if (!visited.has(screen)) setVisited(new Set([...visited, screen]));

  useEffect(() => onJobFinished(toast), [toast]);

  useEffect(() => {
    applyTheme(savedTheme());
    api("/session").then(async (data) => {
      if (!data.authentication_required || data.google_user) {
        const members = await api("/team-members");
        setMemberNames(members);
        data.members = members;
      }
      session.set({ ...data, loaded: true });
      const url = new URL(location.href);
      const failure = url.searchParams.get("auth");
      if (data.google_enabled && failure) {
        setAuthError(AUTH_ERRORS[failure] || AUTH_ERRORS.failed);
        navigate(href("settings"), { replace: true });
      }
    }).catch(() => session.set((s) => ({ ...s, loaded: true })));
  }, []);

  useEffect(() => {
    if (allowed) pollJobs();
  }, [allowed]);

  useEffect(() => {
    if (screen !== view) navigate(href(screen), { replace: true });
  }, [screen, view]);

  useEffect(() => {
    if (sess.loaded) titles.current.get(screen)?.focus({ preventScroll: true });
  }, [sess.loaded, screen, titles]);

  return (
    <>
      <a className="skip-link" href="#main-content" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>
        본문으로 건너뛰기
      </a>
      <div className="app">
        <Sidebar active={sess.loaded ? screen : null} />
        <div className="main-col">
          <main id="main-content" ref={main} className="workspace-shell" tabIndex={-1}>
            {sess.loaded && [...visited].map((name) => {
              if (!allowed && name !== "settings") return null;
              const Screen = SCREENS[name];
              const active = name === screen;
              return <div key={name} hidden={!active}>
                <ScreenTitleContext.Provider value={titleRef(name)}>
                  <Screen active={active} authError={name === "settings" ? authError : undefined} />
                </ScreenTitleContext.Provider>
              </div>;
            })}
          </main>
        </div>
      </div>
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
