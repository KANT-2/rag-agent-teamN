/** 접속 설정: Google 로그인, 이 탭의 OpenAI 키, 개인 API 키, 모델 목록 갱신, 화면 테마. */
import { useEffect, useState } from "react";

import { useConfirm } from "../components/feedback.jsx";
import { Modal } from "../components/Modal.jsx";
import { Button, Status } from "../components/ui.jsx";
import { api, setOpenAIKey, useOpenAIKey, useSession } from "../lib/api.js";
import { fmtTime } from "../lib/format.js";
import { useAction } from "../lib/hooks.js";
import { catalogFreshness, loadModels, useModels } from "../lib/models.js";
import { savedTheme, setTheme } from "../lib/theme.js";

/** 키 상태 한 줄: 구별 표시 · 발급 · 만료 · 마지막 사용. */
function keySummary(info) {
  const used = info.last_used_at ? fmtTime(info.last_used_at) : "아직 안 씀";
  const state = info.expired ? "만료됨 (재발급하세요)" : "발급됨";
  return `${state} · 구별 표시 ${info.fingerprint} · 발급 ${fmtTime(info.created_at)}`
    + ` · 만료 ${fmtTime(info.expires_at)} · 마지막 사용 ${used}`;
}

/** 개인 API 키: 발급·재발급·폐기. 키 원문은 발급 직후 한 번만 보여 준다. */
function ApiKeySection({ open }) {
  const confirm = useConfirm();
  const [info, setInfo] = useState(null);  // null: 아직 모름 (불러오는 중이거나 불러오지 못함)
  const [issued, setIssued] = useState("");
  const [note, setNote] = useState("");
  const [loadError, setLoadError] = useState(null);

  useEffect(() => {
    // 창을 열 때마다 처음부터 다시 불러온다. 지난번 상태를 잠깐이라도 보여 주지 않는다.
    setInfo(null);
    setLoadError(null);
    if (!open) { setIssued(""); setNote(""); return undefined; }
    const controller = new AbortController();
    api("/api-key", { signal: controller.signal }).then(setInfo).catch((error) => {
      if (!controller.signal.aborted) setLoadError(error);
    });
    return () => controller.abort();
  }, [open]);

  const [issue, issueState] = useAction(async () => {
    if (info === null) return;  // 지금 키가 있는지 모르면 발급하지 않는다 (확인 없이 기존 키를 바꾸지 않게)
    if (info.exists && !await confirm({ title: "API 키 재발급",
      message: "지금 키는 바로 쓸 수 없게 됩니다. 이 키를 쓰는 곳(튜터님·스크립트)에 새 키를 다시 알려야 합니다.",
      ok: "재발급" })) return;
    const { key: newKey, ...rest } = await api("/api-key", { method: "POST" });
    setIssued(newKey);
    setInfo({ exists: true, ...rest });
    setNote("");
  });
  const [revoke, revokeState] = useAction(async () => {
    if (!await confirm({ title: "API 키 삭제", message: "이 키로는 더 이상 API 를 부를 수 없습니다.", ok: "삭제" })) return;
    await api("/api-key", { method: "DELETE", as: "none" });
    setIssued("");
    setInfo((old) => ({ ...old, exists: false }));
    setNote("API 키를 지웠습니다.");
  });
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(issued);
      setNote("키를 복사했습니다.");
    } catch {
      setNote("복사하지 못했습니다. 칸을 눌러 직접 복사하세요.");
    }
  };

  return (
    <section className="modal-section">
      <h3>API 키</h3>
      <p className="note">
        다른 사람이나 프로그램이 이 랩의 API 를 부를 때 쓰는 열쇠입니다 (OpenAI 키와 다릅니다).
        요청 머리말에 <code>Authorization: Bearer 키</code> 를 넣으면 내 계정으로 처리됩니다.
        키로는 조회와 질문(<code>POST /api/query</code>)만 할 수 있습니다.
        {info && ` 키는 발급 후 ${info.ttl_days}일 동안 쓸 수 있고, 질문은 ${
          info.queries_per_hour ? `1시간에 ${info.queries_per_hour}번까지입니다.` : "횟수 제한이 없습니다."}`}
      </p>
      <Status error={loadError}>
        {loadError ? "API 키 상태를 불러오지 못했습니다. 창을 닫았다가 다시 열어 주세요."
          : info === null ? "불러오는 중…"
          : info.exists ? keySummary(info) : "아직 발급하지 않았습니다."}
      </Status>
      {issued && (
        <div className="field">
          <label htmlFor="issued-api-key">새 API 키 (이 창을 닫으면 다시 볼 수 없습니다)</label>
          <div className="query-bar">
            <input id="issued-api-key" type="text" className="mono" readOnly value={issued}
                   onFocus={(event) => event.currentTarget.select()} />
            <button type="button" className="btn btn-sm" onClick={copy}>복사</button>
          </div>
        </div>
      )}
      <div className="actions">
        {/* 지금 키가 있는지 모르는 동안(불러오는 중·실패)에는 누를 수 없다. */}
        <Button className="btn btn-primary" busy={issueState.busy} disabled={info === null} onClick={issue}>
          {info?.exists ? "재발급" : "발급"}
        </Button>
        {info?.exists && <Button className="btn btn-quiet" busy={revokeState.busy} onClick={revoke}>삭제</Button>}
      </div>
      <Status error={issueState.error || revokeState.error}>{note}</Status>
    </section>
  );
}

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
        <h3>OpenAI API 키</h3>
        <p className="note">이 탭에만 저장됩니다.{key ? " 지금 저장된 키가 있습니다." : ""}</p>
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
      {canUseApi && sess.google_user && <ApiKeySection open={open} />}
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
