import { ToolConnections } from "../components/ToolConnections.jsx";
import { PersonalApiKeySettings, RemoteLabSettings } from "../components/remote-sync/RemoteSync.jsx";
import { CacheBlock } from "../components/CacheBlock.jsx";
import { Field, Select, TextInput } from "../components/form.jsx";
import { useState } from "react";

import { Button, ScreenTitle, Status } from "../components/ui.jsx";
import { api, apiUrl, session, setOpenAIKey, setPersonalOpenAIConfigured, useOpenAIKey, useSession } from "../lib/api.js";
import { creatorLabel, setMemberNames } from "../lib/format.js";
import { useAction } from "../lib/hooks.js";
import { catalogFreshness, loadModels, useModels } from "../lib/models.js";
import { savedTheme, setTheme } from "../lib/theme.js";

export function Settings({ active, authError }) {
  const sess = useSession();
  const tabKey = useOpenAIKey();
  const [nickname, setNickname] = useState(null);
  const [rename, renaming] = useAction(async () => {
    const profile = await api("/team-members/me", { method: "PUT", body: { display_name: nickname ?? sess.profile?.display_name } });
    const members = await api("/team-members");
    setMemberNames(members);
    session.set((prior) => ({ ...prior, profile, members }));
    return "닉네임을 바꿨어요.";
  });
  const [draft, setDraft] = useState("");
  const [keyNote, setKeyNote] = useState("");
  const [theme, setThemeChoice] = useState(savedTheme);
  const canUseApi = sess.loaded && (!sess.google_enabled || Boolean(sess.google_user));
  const configured = sess.google_enabled ? sess.personal_openai : Boolean(tabKey);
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
      setKeyNote("작업용 OpenAI 키를 계정에 저장했어요.");
    } else {
      setOpenAIKey(key);
      setKeyNote("현재 탭에 OpenAI 키를 저장했어요.");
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
    setKeyNote("저장된 작업용 OpenAI 키를 지웠어요.");
  });
  const keyBusy = saving.busy || removing.busy;

  return (
    <section id="view-settings" className="view-section">
      <header className="page-head"><div><ScreenTitle>설정</ScreenTitle><p>닉네임과 모델 키를 준비해요. 같은 계산을 다시 쓰는 방법도 바꿀 수 있어요.</p></div><Button className="btn btn-primary" onClick={()=>document.getElementById("openai-key")?.focus()}>키 설정 확인</Button></header>
      {sess.google_enabled && (
        <section className="block" aria-labelledby="settings-google">
          <h2 id="settings-google">Google 로그인</h2>
          <div className="actions">
            {sess.google_user
              ? <Button id="google-logout" className="btn btn-quiet" busy={logoutState.busy} onClick={logout}>로그아웃</Button>
              : <a id="google-login" className="btn btn-primary" href={apiUrl("/auth/google/login")}>Google로 로그인</a>}
          </div>
          <Status error={logoutState.error || (authError ? new Error(authError) : null)}>{sess.google_user ? creatorLabel(sess.google_user) : null}</Status>
        </section>
      )}
      {canUseApi && <section className="block" aria-labelledby="settings-nickname">
        <h2 id="settings-nickname">내 닉네임</h2>
        <form className="inline-form" onSubmit={(event) => { event.preventDefault(); rename(); }}>
          <Field label="닉네임"><TextInput value={nickname ?? sess.profile?.display_name ?? ""} minLength={2} maxLength={30}
            required onChange={(event) => setNickname(event.target.value)} /></Field>
          <Button type="submit" busy={renaming.busy}>닉네임 바꾸기</Button>
        </form>
        <Status error={renaming.error}>{renaming.result}</Status>
      </section>}
      <section className="block" aria-labelledby="settings-openai-key">
        <h2 id="settings-openai-key">작업용 OpenAI API 키</h2>
        <p className="note">{sess.google_enabled
          ? "계정에 암호화해 저장해요. 다음에 로그인하면 임베딩과 답변 생성에 사용할 수 있어요."
          : "현재 탭의 임베딩과 답변 생성에 써요."}
          {configured && " 저장된 키가 있어요."}</p>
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
        {sess.google_enabled && !canUseApi && <p className="note">Google 로그인 후 저장할 수 있어요.</p>}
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
      {canUseApi && <RemoteLabSettings active={active} />}
      {canUseApi && <PersonalApiKeySettings active={active}/>}
      {canUseApi && <CacheBlock active={active} />}
      <section className="block" aria-labelledby="settings-theme">
        <h2 id="settings-theme">화면 테마</h2>
        <Field label="색상 모드"><Select fit value={theme} onChange={(e) => { setThemeChoice(e.target.value); setTheme(e.target.value); }}>
            <option value="system">시스템 설정 따르기</option>
            <option value="light">라이트</option>
            <option value="dark">다크</option>
          </Select>
        </Field>
      </section>
      {canUseApi && <ToolConnections active={active} />}
    </section>
  );
}
