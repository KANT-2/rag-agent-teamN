import { Modal } from "./components/Modal.jsx";
import { DATA_VIEWS } from './components/DataNav.jsx';
import { GlossaryPanel } from "./components/Glossary.jsx";
import { glossary, plain } from "./lib/glossary.js";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

import { Avatar } from "./components/Avatar.jsx";
import { FeedbackProvider, useToast } from "./components/feedback.jsx";
import { PreviewProvider } from "./components/previews.jsx";
import { StageSettingsProvider } from "./components/StageSettings.jsx";
import { Tooltip } from "./components/Tooltip.jsx";
import { Button, ScreenTitleContext } from "./components/ui.jsx";
import { Artifacts } from "./screens/Artifacts.jsx";
import { Chunking } from "./screens/Chunking.jsx";
import { Embedding } from "./screens/Embedding.jsx";
import { Experiments } from "./screens/Experiments.jsx";
import { Jobs } from "./screens/Jobs.jsx";
import { Home } from "./screens/Home.jsx";
import { Pdf } from "./screens/Pdf.jsx";
import { Retrieval } from "./screens/Retrieval.jsx";
import { Settings } from "./screens/Settings.jsx";
import { Submission } from "./screens/Submission.jsx";
import { Traces } from "./screens/Traces.jsx";
import { Workbench } from "./screens/workbench/Workbench.jsx";
import { api, session, useSession } from "./lib/api.js";
import { onJobFinished, pollJobs, useJobs } from "./lib/jobs.js";
import { href, navigate, useRoute } from "./lib/router.js";
import { setMemberNames } from "./lib/format.js";
import { applyTheme, savedTheme } from "./lib/theme.js";

/** 화면 목록 (주소 /이름). nav 가 있으면 사이드바 그 묶음에 label 로 보인다. */
const VIEWS = [
  { name: "jobs", Screen: Jobs },
  { name: "home", Screen: Home, nav: "실행", label: "개요" },
  { name: "rag-work", Screen: Workbench, nav: "실행", label: "단계별로 만들기" },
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

const NAV = [["home", plain("home")], ["rag-work", plain("workbench"), "question"], ["pdf", plain("data"), "prep"],
  ["experiments", plain("experiments"), "compare"], ["traces", plain("trace")], ["jobs", plain("jobs")], ["submission", plain("submission")]];

const AUTH_ERRORS = {
  failed: "Google 로그인 응답을 확인하지 못했어요. 다시 시도하세요.",
  denied: "이 Google 계정에는 접근 권한이 없어요.",
  unavailable: "Google 로그인에 연결하지 못했어요.",
};

function TopBar({ active }) {
  const sess = useSession();
  const jobs = useJobs();
  const [menuOpen,setMenuOpen]=useState(false);
  const menuTrigger=useRef(null);
  const closeMenu=()=>{setMenuOpen(false);requestAnimationFrame(()=>menuTrigger.current?.focus());};
  const nav = useRef(null);
  const dataActive = DATA_VIEWS.includes(active);
  useEffect(() => {
    nav.current?.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [active]);
  const activeCount=(jobs.counts.running || 0)+(jobs.counts.queued || 0);
  const failedCount=jobs.counts.failed || 0;
  const jobLabel=`작업 큐, 진행 중 ${activeCount}개${failedCount ? `, 멈춘 작업 ${failedCount}개` : ''}`;
  const jobBadge=<span className="nav-job-indicators" aria-hidden="true"><span className="nav-job-count">{activeCount>99?'99+':activeCount}</span><span className="nav-job-alert" data-failed={failedCount>0}/></span>;
  const nickname = sess.profile?.display_name || "함께 타는 사람";
  return <header className="top-bar">
    <a className="transit-brand" href={href("home")}>
      <svg width="34" height="34" viewBox="0 0 34 34" fill="none" aria-hidden="true"><path d="M5 26V15a10 10 0 0 1 10-10h14" stroke="var(--line-prep)" strokeWidth="4" strokeLinecap="round" /><path d="M5 26h24" stroke="var(--line-question)" strokeWidth="4" strokeLinecap="round" /><circle cx="15" cy="26" r="4.5" fill="var(--surface)" stroke="var(--station-ink)" strokeWidth="2.5" /></svg>
      <span><strong>Brother RAG Lab</strong><small>매뉴얼 질문 실험실</small></span>
    </a>
    <nav ref={nav} className="top-nav" aria-label="작업 공간">{NAV.map(([view, label, line]) => <a key={view} href={href(view)}
      aria-current={(view === "pdf" ? dataActive : active === view) ? "page" : undefined} aria-label={view==='jobs'?jobLabel:undefined}>
      {line && <span className={`nav-line ${line}`} aria-hidden="true" />}{label}{view==='jobs' && jobBadge}</a>)}</nav>
    <div className="mobile-route-menu"><span>{dataActive?`${plain('data')} · ${plain(active)}`:NAV.find(([name])=>name===active)?.[1] || (active==='settings'?'설정':'만든 결과물')}</span><Button ref={menuTrigger} aria-haspopup="dialog" aria-expanded={menuOpen} onClick={()=>setMenuOpen(true)}>메뉴</Button></div>
    {menuOpen && <Modal open title="화면 메뉴" id="mobile-menu" size="sm" onClose={closeMenu}><nav className="mobile-menu-links" aria-label="화면 고르기">{[...NAV,['settings','설정']].map(([view,label,line])=><a key={view} className="btn" href={href(view)} aria-current={(view==='pdf'?dataActive:active===view)?'page':undefined} aria-label={view==='jobs'?jobLabel:undefined} onClick={()=>setMenuOpen(false)}>{line && <span className={`nav-line ${line}`} aria-hidden="true"/>}{label}{view==='jobs' && jobBadge}</a>)}</nav></Modal>}
    <div className="top-account"><GlossaryPanel /><span className="my-nickname"><Avatar name={nickname} /><span>{nickname} 님</span></span>
      <a href={href("settings")} aria-current={active === "settings" ? "page" : undefined}>설정</a></div>
  </header>;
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
  const { view, params } = useRoute();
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
        const members = await api("/team-members").catch(() => []);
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
    if (screen !== view || (screen === "jobs" && location.pathname !== "/jobs")) navigate(href(screen, Object.fromEntries(params)), { replace: true });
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
        <TopBar active={screen} />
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
