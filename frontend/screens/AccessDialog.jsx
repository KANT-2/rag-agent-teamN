/** 접속 설정: Google 로그인, 이 탭의 OpenAI 키, 모델 목록 갱신, 화면 테마. */
import { useState } from "react";

import { Modal } from "../components/Modal.jsx";
import { Button, Status } from "../components/ui.jsx";
import { api, setOpenAIKey, useOpenAIKey, useSession } from "../lib/api.js";
import { useAction } from "../lib/hooks.js";
import { catalogFreshness, loadModels, useModels } from "../lib/models.js";
import { savedTheme, setTheme } from "../lib/theme.js";

export function AccessDialog({ open, onClose, authError }) {
  const sess = useSession();
  const key = useOpenAIKey();
  const [draft, setDraft] = useState("");
  const [keyNote, setKeyNote] = useState("");
  const [theme, setThemeChoice] = useState(savedTheme);
  const canUseApi = !sess.google_enabled || Boolean(sess.google_user);
  const models = useModels(open && canUseApi);
  const [logout, logoutState] = useAction(async () => {
    await api("/auth/logout", { method: "POST", as: "none" });
    location.reload();
  });

  const saveKey = (event) => {
    event.preventDefault();
    if (!draft.trim()) return;
    setOpenAIKey(draft.trim());
    setDraft("");
    setKeyNote("OpenAI 키를 현재 브라우저 탭 세션에 저장했습니다.");
  };

  return (
    <Modal open={open} onClose={onClose} title="접속 설정" size="sm"
           initialFocus={sess.google_enabled ? (sess.google_user ? "#google-logout" : "#google-login") : "#openai-key"}>
      {sess.google_enabled && (
        <section className="modal-section">
          <h3>Google 로그인</h3>
          <div className="query-bar">
            {sess.google_user
              ? <Button id="google-logout" className="btn btn-quiet" busy={logoutState.busy} onClick={logout}>로그아웃</Button>
              : <a id="google-login" className="btn btn-primary" href="/api/auth/google/login">Google로 로그인</a>}
          </div>
          <Status error={logoutState.error || (authError ? new Error(authError) : null)}>{sess.google_user}</Status>
        </section>
      )}
      <section className="modal-section">
        <h3>작업용 OpenAI API 키</h3>
        <p className="note">임베딩과 인덱스 빌드 등 랩 작업에 사용합니다. 이 탭에만 저장됩니다.{key ? " 저장된 키가 있습니다." : ""}</p>
        <form className="query-bar" onSubmit={saveKey}>
          <label htmlFor="openai-key" className="sr-only">OpenAI API 키</label>
          <input id="openai-key" type="password" placeholder="sk-…" autoComplete="off" value={draft}
                 onChange={(e) => setDraft(e.target.value)} />
          <button type="submit" className="btn btn-primary">저장</button>
          <button type="button" className="btn btn-quiet"
                  onClick={() => { setOpenAIKey(""); setKeyNote("세션에 저장된 OpenAI 키를 지웠습니다."); }}>지우기</button>
        </form>
        <Status>{keyNote}</Status>
      </section>
      {canUseApi && (
        <section className="modal-section">
          <h3>OpenAI 모델 목록</h3>
          <div className="actions">
            <button type="button" className="btn" onClick={() => loadModels({ refresh: true })}>모델 목록 갱신</button>
          </div>
          <Status error={models?.stale || models?.status === "denied" ? new Error(catalogFreshness(models)) : null}>
            {catalogFreshness(models)}
          </Status>
        </section>
      )}
      <section className="modal-section">
        <h3>화면 테마</h3>
        <label className="field">색상 모드
          <select value={theme} onChange={(e) => { setThemeChoice(e.target.value); setTheme(e.target.value); }}>
            <option value="system">시스템 설정 따르기</option>
            <option value="light">라이트</option>
            <option value="dark">다크</option>
          </select>
        </label>
      </section>
    </Modal>
  );
}
