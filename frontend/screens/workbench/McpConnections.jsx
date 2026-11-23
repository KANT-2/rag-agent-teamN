import { useEffect, useId, useRef, useState } from "react";
import { api } from "../../lib/api.js";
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
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState({ url: null, snapshots: [] });
  const [selected, select] = useState([]);
  const [side, setSide] = useState("current");
  const [code, setCode] = useState(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const [copiedText, setCopiedText] = useState("");

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    api(`${libraryPath}/snapshots`, { signal: controller.signal }).then((value) => {
      if (controller.signal.aborted) return;
      setData(value);
      select((prior) => {
        const keep = prior.filter((id) => value.snapshots.some((item) => item.snapshot_id === id && hasPrompt(item)));
        const first = value.snapshots.find((item) => item.work_id === work.work_id && hasPrompt(item));
        return keep.length || !first ? keep : [first.snapshot_id];
      });
    }).catch((error) => {
      if (!controller.signal.aborted) setStatus({ error: true, text: error.message });
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [open, work.work_id]);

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
    setCode(null);
    setCopiedText("");
    setStatus(null);
  }

  const pin = () => action(async () => {
    const item = await api(`${workPath(work.work_id)}/mcp-snapshots`, {
      method: "POST", body: { revision: work.revision, side },
    });
    setData((previous) => ({ ...previous, snapshots: [item, ...previous.snapshots.filter((entry) => entry.snapshot_id !== item.snapshot_id)] }));
    if (hasPrompt(item)) select((previous) => [...new Set([...previous, item.snapshot_id])]);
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
    const result = await api(`${libraryPath}/prompts`, { method: "POST", body: { snapshot_ids: selected } });
    if (!dialog.current?.open) return;
    try {
      await copy(result.text);
    } catch {
      setCopiedText(result.text);
      setStatus({ text: "아래 텍스트를 선택해 복사하세요." });
    }
  });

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
            <button type="button" className="btn" disabled={busy || loading || !work.completed.length} onClick={pin}>결과 고정</button>
          </div>
          {data.snapshots.length > 0 && <>
            <ul className="rows mcp-prompt-list">
              {data.snapshots.map((item) => <li key={item.snapshot_id}>
                <label className="checkbox-label">
                  <input type="checkbox" checked={selected.includes(item.snapshot_id)} disabled={!hasPrompt(item) || busy}
                    onChange={(event) => {
                      const checked = event.target.checked;
                      setCopiedText("");
                      select((previous) => checked ? [...previous, item.snapshot_id] : previous.filter((id) => id !== item.snapshot_id));
                    }} />
                  <span>{item.name} · {item.side === "baseline" ? "A 기준" : "현재 결과"} · 버전 {item.revision}
                    {!hasPrompt(item) && <small className="faint"> · 프롬프트 작성 전</small>}
                  </span>
                </label>
              </li>)}
            </ul>
            <div className="actions">
              <button type="button" className="btn btn-primary" disabled={busy || !selected.length}
                onClick={copyPrompts}>프롬프트 복사{selected.length > 1 ? ` (${selected.length}개)` : ""}</button>
            </div>
            {copiedText && <textarea aria-label="복사할 프롬프트" readOnly value={copiedText}
              onFocus={(event) => event.currentTarget.select()} />}
          </>}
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
        <p className={`status-text${status?.error ? " error" : ""}`} role="status">{status?.text || ""}</p>
      </div>
    </dialog>
  </>;
}
