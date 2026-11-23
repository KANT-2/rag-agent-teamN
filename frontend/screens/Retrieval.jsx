import { useState } from "react";
import { DEFAULT_SEARCH, IndexSelect, SearchFields, supportsDense } from "../components/SearchSettings.jsx";
import { HitList } from "../components/previews.jsx";
import { Button, Empty, Status } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { fmtMs } from "../lib/format.js";
import { useAction } from "../lib/hooks.js";
import { defaultConfig, indexes } from "../lib/resources.js";
import { readStorage, writeStorage } from "../lib/store.js";
import { BuildIndexDialog } from "./BuildIndexDialog.jsx";
import { LabHeader, SaveSettingButton } from "./labs/LabControls.jsx";

const PREF_KEY = "rag-lab-prefs";
const RETRIEVAL_PREFS = { method: "ret-method", top_k: "ret-topk", model_filter: "ret-model-filter", rerank: "ret-rerank" };

function savedSearch() {
  const prefs = readStorage(localStorage, PREF_KEY, {});
  return Object.fromEntries(Object.entries(RETRIEVAL_PREFS).map(([key, pref]) =>
    [key, prefs[pref] ?? DEFAULT_SEARCH[key]]));
}

export function Retrieval() {
  const { data: all = [], error: indexError } = indexes.use();
  const { data: config, error: configError } = defaultConfig.use();
  const [preferred, select] = useState("");
  const [saved, setSaved] = useState(savedSearch);
  const [building, setBuilding] = useState(false);
  const ready = all.filter((item) => item.status === "ready");
  const selected = ready.find((item) => item.index_version === preferred) || ready[0];
  const index = selected?.index_version || "";
  const dense = supportsDense(selected);
  const quick = { ...saved, method: dense ? saved.method : "bm25", top_k: saved.top_k === "" ? "" : Number(saved.top_k) };
  function update(next) {
    setSaved(next);
    const prefs = readStorage(localStorage, PREF_KEY, {});
    for (const [field, key] of Object.entries(RETRIEVAL_PREFS)) prefs[key] = next[field];
    writeStorage(localStorage, PREF_KEY, prefs);
  }
  const [run, { busy, error, result }] = useAction(async (question) => {
    if (!question) throw new Error("질문을 입력하세요.");
    const output = await api("/labs/retrieval", { method: "POST", sendKey: true,
      body: { question, index_version: index, config, quick } });
    if (output.error) throw new Error(output.error);
    return output;
  });
  const hits = result?.retrieval || [];
  return <section id="view-retrieval" className="view-section">
    <LabHeader stage="retrieval" title="검색" />
    <section id="lab-retrieval" className="lab-pane">
      <form id="ret-form" className="form-stack keep" onSubmit={(e) => {
        e.preventDefault();
        run(new FormData(e.currentTarget).get("question").trim());
      }}>
        <div className="query-bar">
          <label htmlFor="ret-question" className="sr-only">질문</label>
          <input id="ret-question" name="question" placeholder="예: 토너 교체 방법" required />
          <Button id="ret-run" type="submit" className="btn btn-primary" busy={busy} disabled={!index || !config}>검색</Button>
        </div>
        <div className="inline-form">
          <label>인덱스 <IndexSelect id="ret-index" items={ready} value={index} onChange={select} required /></label>
          <Button onClick={() => setBuilding(true)}>인덱스 빌드…</Button>
          <SearchFields prefix="ret" value={quick} onChange={update} dense={dense} />
          <SaveSettingButton stage="retrieval" config={quick} disabled={!quick.top_k}>검색 설정 저장</SaveSettingButton>
        </div>
      </form>
      {!index && <p id="ret-index-empty" className="note">검색하려면 준비된 인덱스가 필요합니다.</p>}
      <Status id="ret-status" error={error || indexError || configError} loading={busy}>{busy && "검색하는 중…"}</Status>
      {result && <section id="ret-result" className="block">
        <div className="block-head"><h2>검색 결과</h2><span className="mono small faint" data-tip={`Trace ${result.trace_id}`}>{hits.length}건 · {fmtMs(result.total_ms)}</span></div>
        {hits.length ? <HitList hits={hits} indexVersion={result.index_version} /> : <Empty>검색 결과가 없습니다.</Empty>}
      </section>}
    </section>
    {building && <BuildIndexDialog onClose={() => setBuilding(false)} />}
  </section>;
}
