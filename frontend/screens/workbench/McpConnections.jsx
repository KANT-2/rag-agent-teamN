import { useId, useRef, useState } from "react";
import { api } from "../../lib/api.js";
import { useAsync } from "../../lib/hooks.js";
import { useConfirm } from "../../components/feedback.jsx";
import { workPath } from "./work-api.js";

const libraryPath = "/rag-work/mcp";
const hasPrompt = (item) => item.stages.some((stage) => stage.key === "prompt");

function ConnectionField({ label, value, onCopy }) {
  const id = useId();
  return <div className="field">
    <label htmlFor={id}>{label}</label>
    <div className="query-bar">
      <input id={id} type="text" className="mono" readOnly value={value} onFocus={(event) => event.currentTarget.select()} />
      <button className="btn btn-sm" type="button" onClick={onCopy} aria-label={`${label} 복사`}>복사</button>
    </div>
  </div>;
}

export function McpConnections({ work }) {
  const confirm = useConfirm();
  const dialog = useRef(null);
  const [open, setOpen] = useState(false);
  const library = useAsync((signal) => api(`${libraryPath}/snapshots`, { signal }), [work.work_id], { enabled: open });
  const data = library.data || { url: null, snapshots: [] };
  // 조회 조건을 복사할 고정 결과. 연결 권한은 계정의 모든 고정 결과에 있다.
  const [picked, setPicked] = useState(null);
  const first = data.snapshots.find((item) => item.work_id === work.work_id);
  const selected = picked === null ? (first ? [first.snapshot_id] : [])
    : picked.filter((id) => data.snapshots.some((item) => item.snapshot_id === id));
  const promptIds = selected.filter((id) => data.snapshots.some((item) => item.snapshot_id === id && hasPrompt(item)));
  const select = (update) => setPicked(update(selected));
  const [side, setSide] = useState("current");
  const [code, setCode] = useState(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const [copiedText, setCopiedText] = useState("");

  async function action(fn) {
    setBusy(true);
    setStatus(null);
    try {
      await fn();
    } catch (failure) {
      setStatus({ error: true, text: failure.message });
    } finally {
      setBusy(false);
    }
  }

  function close() {
    setOpen(false);
    setPicked((prior) => (prior?.length ? prior : null));
    setCode(null);
    setCopiedText("");
    setStatus(null);
  }

  const pin = () => action(async () => {
    const item = await api(`${workPath(work.work_id)}/mcp-snapshots`, {
      method: "POST", body: { revision: work.revision, side },
    });
    library.set((previous) => ({ ...previous, snapshots: [item, ...previous.snapshots.filter((entry) => entry.snapshot_id !== item.snapshot_id)] }));
    select((previous) => [...new Set([...previous, item.snapshot_id])]);
    setStatus({ text: "결과를 고정했습니다." });
  });

  const issueCode = () => action(async () => {
    const next = await api(`${libraryPath}/connection`, { method: "POST" });
    if (dialog.current?.open) setCode(next);
  });

  const revoke = async () => {
    if (!await confirm({ title: "MCP 연결 해제", message: "내 고정 결과에 대한 모든 MCP 연결과 승인 코드를 폐기합니다.", ok: "연결 해제" })) return;
    await action(async () => {
      await api(`${libraryPath}/connection`, { method: "DELETE", as: "none" });
      setCode(null);
      setStatus({ text: "모든 MCP 연결을 해제했습니다." });
    });
  };

  async function copy(value) {
    await navigator.clipboard.writeText(value);
    setStatus({ text: "복사했습니다." });
  }

  const copyPrompts = () => action(async () => {
    setCopiedText("");
    const result = await api(`${libraryPath}/prompts`, { method: "POST", body: { snapshot_ids: promptIds } });
    if (!dialog.current?.open) return;
    try {
      await copy(result.text);
    } catch {
      setCopiedText(result.text);
      setStatus({ text: "아래 텍스트를 선택해 복사하세요." });
    }
  });

  const copyScope = () => action(() => copy([
    "Brother RAG Lab MCP에서 다음 고정 결과만 사용하세요. 다른 고정 결과로 대체하지 마세요.",
    ...data.snapshots.filter((item) => selected.includes(item.snapshot_id)).map((item) =>
      `${item.name} · ${item.side === "baseline" ? "A 기준" : "현재 결과"} · 버전 ${item.revision}`
      + ` · 문서: ${item.source_files.join(", ")} · snapshot_id: ${item.snapshot_id}`),
    `search에는 snapshot_ids=${JSON.stringify(selected)}를 전달하고, 특정 문서를 요청하면 source_files도 지정하세요.`,
    "get_snapshot/read_stage에는 해당 snapshot_id를 명시하세요. 응답의 scope와 문서·버전을 확인하고 근거를 제시하세요.",
  ].join("\n")));

  return <>
    <button type="button" className="btn btn-sm" aria-haspopup="dialog" onClick={() => {
      dialog.current.showModal();
      setOpen(true);
    }}>MCP 연결</button>
    <dialog ref={dialog} className="modal modal-sm" aria-labelledby="mcp-connections-title" onClose={close}
      onClick={(event) => { if (event.target === event.currentTarget) event.currentTarget.close(); }}>
      <header className="modal-head">
        <h2 id="mcp-connections-title">MCP 연결</h2>
        <button type="button" className="btn btn-quiet btn-sm" aria-label="닫기" onClick={() => dialog.current.close()}>×</button>
      </header>
      <div className="modal-body">
        <section className="modal-section">
          <h3>고정 결과</h3>
          <div className="actions">
            {work.comparison && <label className="inline-label">대상
              <select value={side} onChange={(event) => setSide(event.target.value)}>
                <option value="current">현재 결과</option>
                <option value="baseline">A 기준 결과</option>
              </select>
            </label>}
            <button type="button" className="btn" disabled={busy || library.loading || !work.completed.length} onClick={pin}>결과 고정</button>
          </div>
          {data.snapshots.length > 0 && <>
            <p className="note">아래 선택은 복사할 조회 조건과 프롬프트에 사용합니다. MCP 연결은 내 고정 결과 전체를 읽을 수 있습니다.</p>
            <ul className="rows mcp-prompt-list">
              {data.snapshots.map((item) => <li key={item.snapshot_id}>
                <label className="checkbox-label">
                  <input type="checkbox" checked={selected.includes(item.snapshot_id)} disabled={busy}
                    onChange={(event) => {
                      const checked = event.target.checked;
                      setCopiedText("");
                      select((previous) => checked ? [...previous, item.snapshot_id] : previous.filter((id) => id !== item.snapshot_id));
                    }} />
                  <span>{item.name} · {item.side === "baseline" ? "A 기준" : "현재 결과"} · 버전 {item.revision}
                    {!hasPrompt(item) && <small className="faint"> · 프롬프트 작성 전</small>}
                    <small className="mcp-source">문서: {item.source_files.join(", ")}</small>
                    <code className="mcp-source">{item.snapshot_id}</code>
                  </span>
                </label>
              </li>)}
            </ul>
            <div className="actions">
              <button type="button" className="btn" disabled={busy || !selected.length} onClick={copyScope}>MCP 조회 조건 복사</button>
              <button type="button" className="btn btn-primary" disabled={busy || !promptIds.length}
                onClick={copyPrompts}>프롬프트 복사{promptIds.length > 1 ? ` (${promptIds.length}개)` : ""}</button>
            </div>
            {copiedText && <textarea aria-label="복사할 프롬프트" readOnly value={copiedText}
              onFocus={(event) => event.currentTarget.select()} />}
          </>}
        </section>
        <section className="modal-section" aria-label="MCP 데이터 선택 기준">
          <h3>문서·고정 결과 선택 기준</h3>
          <p className="note">고정 결과 ID를 지정하면 그 시점의 문서·버전만 읽습니다. ID를 생략한 단일 조회는 가장 최근에 고정한 결과를,
            검색은 내 고정 결과 전체를 대상으로 합니다. 이후 작업을 수정해도 고정된 결과는 바뀌지 않습니다.</p>
          {data.snapshots[0] && <p className="small">기본 단일 조회: {data.snapshots[0].name} · 버전 {data.snapshots[0].revision}
            <code className="mcp-source">{data.snapshots[0].snapshot_id}</code></p>}
          <p className="note">검색은 각 고정 결과에서 텍스트가 있는 첫 단계만 사용합니다:
            컨텍스트 → 재정렬 → 결합 → 벡터 검색 → BM25 → 청킹 → PDF 분석.
            키워드 일치 수, 행 순위, 최신 고정 순으로 최대 10건을 돌려주며, 응답의 scope에서 대상과 단계를 확인할 수 있습니다.</p>
        </section>
        {data.url && <section className="modal-section">
          <h3>클라이언트 연결</h3>
          <ConnectionField label="MCP 주소" value={data.url} onCopy={() => action(() => copy(data.url))} />
          <p className="note">ChatGPT·Codex·Claude·Gemini에서 한 번 승인하면, 이후 내가 고정하는 결과도 함께 읽을 수 있습니다.</p>
          <div className="actions">
            <button type="button" className="btn" disabled={busy} onClick={issueCode}>승인 코드 발급</button>
            <button type="button" className="btn btn-quiet" disabled={busy} onClick={revoke}>연결 해제</button>
          </div>
          {code && <>
            <ConnectionField label="일회용 승인 코드" value={code.code} onCopy={() => action(() => copy(code.code))} />
            <p className="note">{code.expires_in / 60}분 동안 한 번 사용할 수 있습니다.</p>
          </>}
        </section>}
        <p className={`status-text${status?.error || (!status && library.error) ? " error" : ""}`} role="status">
          {status?.text || library.error?.message || ""}
        </p>
      </div>
    </dialog>
  </>;
}
