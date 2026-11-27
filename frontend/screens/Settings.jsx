import { useState } from "react";

import { PersonalOpenAISettings } from "../components/PersonalOpenAI.jsx";
import { CopyText } from "../components/CopyText.jsx";
import { Field, Select, TextInput } from "../components/form.jsx";
import { Button, ScreenTitle, Status } from "../components/ui.jsx";
import { api, apiUrl, session, sessionIdentity, useSession } from "../lib/api.js";
import { creatorLabel, setMemberNames } from "../lib/format.js";
import { useAction } from "../lib/hooks.js";
import { useScreenParams, href } from "../lib/router.js";
import { personalKeySettingsHref } from "../lib/personal-openai.js";
import { savedTheme, setTheme } from "../lib/theme.js";

const AGENT_STEPS = (origin) => [
  ["1. 서버 주소", `export RAG_LAB_URL=${origin}`],
  ["2. Google 계정으로 실험 도구 연결", "python -m lab login"],
  ["3. 내 키로 서버에서 실험 실행 → 기록 받기", "python -m lab run --config configs/baseline.yaml \\\n  --dataset golden_500_dev_20261125 --title \"무엇을 바꿨는지\" \\\n  --hypothesis \"왜 좋아질 것 같은지\" --parent <기준-replay-ID>"],
  ["4. 공유 (기록만 커밋하고 push, 서버 동기화)", "python -m lab push experiment-data/replay/<ID>.replay.json"],
  ["5. 다른 기록 보기·비교·재현 요청", "python -m lab list --dataset golden_500_dev_20261125\npython -m lab compare <기준-ID> <비교-ID>\npython -m lab reproduce <replay-ID>"],
];

function AgentSetup() {
  const steps = AGENT_STEPS(location.origin);
  return <details className="block connection-guide"><summary>실험 도구 연결 안내 · Claude Code / Codex</summary>

    <p className="note">먼저 이 설정 화면에서 내 OpenAI 키를 저장하고, 아래 명령으로 Google 계정과 실험 도구를 연결하세요. 로컬에서 <code>OPENAI_API_KEY</code>를 따로 지정하지 않았다면 로그인 계정에 저장한 내 키를 사용합니다. OpenAI 호출 비용은 선택한 키의 계정에 청구됩니다.
      설정과 데이터셋을 보내면 서버가 전체 파이프라인을 실행합니다. 결과를 <code>experiment-data/</code>에 커밋·push하면 사이트에서 확인할 수 있습니다. 키가 필요 없는 검색·오프라인 실험도 그대로 실행할 수 있습니다.
      실험 규칙은 저장소의 <code>AGENTS.md</code>와 <code>CLAUDE.md</code>를 따르며, 공유 자산은 <code>git lfs install</code> 후 Git LFS로 올립니다.</p>
    {steps.map(([title, command]) => <div key={title} className="form-stack">
      <h3 className="small">{title}</h3>
      <pre className="code-box">{command}</pre>
      <CopyText text={command} label={`${title} 명령 복사`} />
    </div>)}
  </details>;
}

export function Settings({ active, authError }) {
  const sess = useSession(),params=useScreenParams(active);
  const returnTo=params.get('return_to')||(params.get('id')&&params.get('tab')==='reproduction'?href('records',{id:params.get('id'),tab:'reproduction',purpose:params.get('purpose'),return_record:params.get('return_record')}):'');
  const loginNext=params.get('section')==='openai'||returnTo?personalKeySettingsHref(returnTo):undefined;
  const [nickname, setNickname] = useState(null);
  const [rename, renaming] = useAction(async () => {
    const profile = await api("/team-members/me", { method: "PUT", body: { display_name: nickname ?? sess.profile?.display_name } });
    const members = await api("/team-members");
    setMemberNames(members);
    session.set((prior) => ({ ...prior, profile, members }));
    return "닉네임을 바꿨어요.";
  });
  const [theme, setThemeChoice] = useState(savedTheme);
  const canUseApi = sess.loaded && (!sess.google_enabled || Boolean(sess.google_user));
  const [logout, logoutState] = useAction(async () => {
    await api("/auth/logout", { method: "POST", as: "none" });
    session.set((prior) => ({ ...prior, google_user: null, personal_openai: false }));
    location.reload();
  });

  return (
    <section id="view-settings" className="view-section lab-page">
      <header className="page-head"><div><ScreenTitle>설정</ScreenTitle><p>계정과 화면 표시를 설정합니다. 결과를 읽고 비교할 때에는 별도 설정이 필요하지 않습니다.</p></div></header>
      {sess.google_enabled && (
        <section className="block" aria-labelledby="settings-google">
          <h2 id="settings-google">Google 로그인</h2>
          <div className="actions">
            {sess.google_user
              ? <Button id="google-logout" className="btn btn-quiet" busy={logoutState.busy} onClick={logout}>로그아웃</Button>
              : <a id="google-login" className="btn btn-primary" href={apiUrl("/auth/google/login",{next:loginNext})}>Google로 로그인</a>}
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
      <PersonalOpenAISettings key={sessionIdentity(sess.google_user)} active={active} returnTo={returnTo}/>
      {canUseApi && <AgentSetup />}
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
