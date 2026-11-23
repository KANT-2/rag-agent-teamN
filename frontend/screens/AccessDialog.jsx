/** 접속 설정: Google 로그인, 작업용 OpenAI 키, 모델 목록 갱신, 화면 테마. */
import { useState } from "react";

import { Modal } from "../components/Modal.jsx";
import { Button, Status } from "../components/ui.jsx";
import { api, setOpenAIKey, setPersonalOpenAIConfigured, useOpenAIKey, useSession } from "../lib/api.js";
import { useAction } from "../lib/hooks.js";
import { catalogFreshness, loadModels, useModels } from "../lib/models.js";
import { savedTheme, setTheme } from "../lib/theme.js";

export function AccessDialog({ open, onClose, authError }) {
  const sess = useSession();
  const tabKey = useOpenAIKey();
  const [draft, setDraft] = useState("");
  const [keyNote, setKeyNote] = useState("");
  const [theme, setThemeChoice] = useState(savedTheme);
  const canUseApi = sess.loaded && (!sess.google_enabled || Boolean(sess.google_user));
  const configured = sess.google_enabled ? sess.personal_openai : Boolean(tabKey);
  const models = useModels(open && canUseApi);
  const [logout, logoutState] = useAction(async () => {
    await api("/auth/logout", { method: "POST", as: "none" });
    setOpenAIKey("");
    location.reload();
  });

  const [saveKey, saving] = useAction(async (key) => {
    setKeyNote("");
    if (sess.google_enabled) {
      await api("/personal-openai-key", { method: "PUT", body: { key } });
      setOpenAIKey("");
      setPersonalOpenAIConfigured(true);
      setKeyNote("작업용 OpenAI 키를 계정에 저장했습니다.");
    } else {
      setOpenAIKey(key);
      setKeyNote("현재 탭에 OpenAI 키를 저장했습니다.");
    }
    setDraft("");
  });
  const [removeKey, removing] = useAction(async () => {
    setKeyNote("");
    if (sess.google_enabled) {
      await api("/personal-openai-key", { method: "DELETE", as: "none" });
      setPersonalOpenAIConfigured(false);
    }
    setOpenAIKey("");
    setKeyNote("저장된 작업용 OpenAI 키를 지웠습니다.");
  });
  const keyBusy = saving.busy || removing.busy;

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
        <p className="note">{sess.google_enabled
          ? "계정에 암호화해 저장합니다. 다음에 로그인하면 임베딩과 답변 생성에 사용할 수 있습니다."
          : "현재 탭의 임베딩과 답변 생성에 사용합니다."}
          {configured && " 저장된 키가 있습니다."}</p>
        {canUseApi && <form className="query-bar" onSubmit={(event) => {
          event.preventDefault();
          const key = draft.trim();
          if (key) saveKey(key);
        }}>
          <label htmlFor="openai-key" className="sr-only">OpenAI API 키</label>
          <input id="openai-key" type="password" placeholder="sk-…" autoComplete="off" value={draft}
                 disabled={keyBusy} maxLength={512} required
                 onChange={(e) => setDraft(e.target.value)} />
          <Button type="submit" className="btn btn-primary" busy={saving.busy} disabled={removing.busy}>
            {configured ? "키 변경" : "저장"}
          </Button>
          {configured && <Button className="btn btn-quiet" busy={removing.busy} disabled={saving.busy} onClick={removeKey}>지우기</Button>}
          {sess.google_enabled && tabKey && !configured && <Button disabled={keyBusy} onClick={() => saveKey(tabKey)}>이 탭의 키 저장</Button>}
        </form>}
        {sess.google_enabled && !canUseApi && <p className="note">Google 로그인 후 저장할 수 있습니다.</p>}
        <Status error={saving.error || removing.error}>{keyNote}</Status>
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
