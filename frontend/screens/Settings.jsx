import { Field, Select, TextInput } from "../components/form.jsx";
import { useState } from "react";

import { Button, ScreenTitle, Status } from "../components/ui.jsx";
import { api, apiUrl, session, setOpenAIKey, setPersonalOpenAIConfigured, useOpenAIKey, useSession } from "../lib/api.js";
import { useAction, useAsync } from "../lib/hooks.js";
import { catalogFreshness, loadModels, useModels } from "../lib/models.js";
import { savedTheme, setTheme } from "../lib/theme.js";

export function Settings({ active, authError }) {
  const sess = useSession();
  const tabKey = useOpenAIKey();
  const [draft, setDraft] = useState("");
  const [keyNote, setKeyNote] = useState("");
  const [theme, setThemeChoice] = useState(savedTheme);
  const canUseApi = sess.loaded && (!sess.google_enabled || Boolean(sess.google_user));
  const configured = sess.google_enabled ? sess.personal_openai : Boolean(tabKey);
  const profile = useAsync((signal) => api("/team-members/me", { signal }), [], { enabled: active && canUseApi });
  const [saveProfile, savingProfile] = useAction(async (fields) => {
    const saved = await api("/team-members/me", { method: "PUT", body: { display_name: fields.get("display_name").trim() } });
    profile.reload();
    return saved;
  });
  const models = useModels(active && canUseApi);
  const [logout, logoutState] = useAction(async () => {
    await api("/auth/logout", { method: "POST", as: "none" });
    session.set((prior) => ({ ...prior, google_user: null, personal_openai: false }));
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
  if (!active) return null;

  return (
    <section id="view-settings" className="view-section">
      <header className="page-head"><ScreenTitle>설정</ScreenTitle></header>
      {canUseApi && <section className="block" aria-label="작성자 이름">
        <h2>작성자 이름</h2>
        <p className="note">이 이름을 기존 기록과 새 작업에 표시하며, 팀원이 이름으로 검색할 수 있습니다.</p>
        {profile.data && <form key={profile.data.display_name} className="inline-form" onSubmit={(event) => {
          event.preventDefault(); saveProfile(new FormData(event.currentTarget));
        }}>
          <Field label="실제 이름" note={`연결 계정: ${profile.data.account}`}>
            <TextInput name="display_name" defaultValue={profile.data.display_name} maxLength={120} required />
          </Field>
          <Button type="submit" busy={savingProfile.busy}>이름 저장</Button>
        </form>}
        <Status error={profile.error || savingProfile.error}>{savingProfile.result !== undefined && "이름을 저장했습니다. 기록 목록을 새로고침하면 반영됩니다."}</Status>
      </section>}
      {sess.google_enabled && (
        <section className="block" aria-labelledby="settings-google">
          <h2 id="settings-google">Google 로그인</h2>
          <div className="actions">
            {sess.google_user
              ? <Button id="google-logout" className="btn btn-quiet" busy={logoutState.busy} onClick={logout}>로그아웃</Button>
              : <a id="google-login" className="btn btn-primary" href={apiUrl("/auth/google/login")}>Google로 로그인</a>}
          </div>
          <Status error={logoutState.error || (authError ? new Error(authError) : null)}>{sess.google_user}</Status>
        </section>
      )}
      <section className="block" aria-labelledby="settings-openai-key">
        <h2 id="settings-openai-key">작업용 OpenAI API 키</h2>
        <p className="note">{sess.google_enabled
          ? "계정에 암호화해 저장합니다. 다음에 로그인하면 임베딩과 답변 생성에 사용할 수 있습니다."
          : "현재 탭의 임베딩과 답변 생성에 사용합니다."}
          {configured && " 저장된 키가 있습니다."}</p>
        {canUseApi && <form className="inline-form" onSubmit={(event) => {
          event.preventDefault();
          const key = draft.trim();
          if (key) saveKey(key);
        }}>
          <Field label={<>
            <span className="sr-only">OpenAI API 키</span>
            </>} width="grow"><TextInput id="openai-key" type="password" placeholder="sk-…" autoComplete="off" value={draft}
                   disabled={keyBusy} maxLength={512} required
                   onChange={(e) => setDraft(e.target.value)} />
          </Field>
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
        <section className="block" aria-labelledby="settings-openai-models">
          <h2 id="settings-openai-models">OpenAI 모델 목록</h2>
          <div className="actions">
            <button type="button" className="btn" onClick={() => loadModels({ refresh: true })}>모델 목록 갱신</button>
          </div>
          <Status error={models?.stale || models?.status === "denied" ? new Error(catalogFreshness(models)) : null}>
            {catalogFreshness(models)}
          </Status>
        </section>
      )}
      <section className="block" aria-labelledby="settings-theme">
        <h2 id="settings-theme">화면 테마</h2>
        <Field label="색상 모드"><Select fit value={theme} onChange={(e) => { setThemeChoice(e.target.value); setTheme(e.target.value); }}>
            <option value="system">시스템 설정 따르기</option>
            <option value="light">라이트</option>
            <option value="dark">다크</option>
          </Select>
        </Field>
      </section>
    </section>
  );
}
