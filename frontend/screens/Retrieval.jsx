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
import { LabVersions, refreshLabVersions, VersionLink, VersionSource } from "./labs/LabVersions.jsx";

const PREF_KEY = "rag-lab-prefs";
const RETRIEVAL_PREFS = { method: "ret-method", top_k: "ret-topk", model_filter: "ret-model-filter", rerank: "ret-rerank" };

function savedSearch() {
  const prefs = readStorage(localStorage, PREF_KEY, {});
  return Object.fromEntries(Object.entries(RETRIEVAL_PREFS).map(([key, pref]) =>
    [key, prefs[pref] ?? DEFAULT_SEARCH[key]]));
}

export function Retrieval({ active }) {
  const { data: all = [], error: indexError } = indexes.use();
  const { data: config, error: configError } = defaultConfig.use();
  const [preferred, select] = useState("");
  const [saved, setSaved] = useState(savedSearch);
  const [sourceStage, setSourceStage] = useState("chunking");
  const [selectedSource, setSource] = useState(null);
  const source = selectedSource?.stage === sourceStage ? selectedSource : null;
  const [inputName, setInputName] = useState("");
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
    if (sourceStage !== "index") {
      if (!source) throw new Error("검색할 버전을 선택하세요.");
      const output = await api("/data/versions/search", { method: "POST", sendKey: true, body: {
        stage: sourceStage, source, question, top_k: Number(quick.top_k),
        ...(sourceStage === "chunking" ? { level: inputName || null } : { index: inputName || null }),
      } });
      refreshLabVersions("retrieval");
      return output;
    }
    const output = await api("/labs/retrieval", { method: "POST", sendKey: true,
      body: { question, index_version: index, config, quick } });
    if (output.error) throw new Error(output.error);
    refreshLabVersions("retrieval");
    return output;
  });
  const hits = result?.retrieval || [];
  const usingIndex = sourceStage === "index";
  const inputNames = sourceStage === "chunking" ? source?.levels : source?.indexes;
  return <section id="view-retrieval" className="view-section">
    <LabHeader title="검색" />
    <section id="lab-retrieval" className="lab-pane">
      <div className="inline-form">
        <label>검색 데이터<select id="ret-source-stage" value={sourceStage} onChange={(event) => {
          setSourceStage(event.target.value); setSource(null); setInputName("");
        }}>
          <option value="chunking">저장된 청킹 버전</option>
          <option value="embedding">저장된 임베딩 버전</option>
          <option value="index">공유 인덱스</option>
        </select></label>
        <Button onClick={() => setBuilding(true)}>인덱스 빌드…</Button>
      </div>
      {!usingIndex && <VersionSource key={sourceStage} stage={sourceStage} active={active} selected={source} alwaysOpen
        onSelect={(record) => { setSource(record); setInputName(""); }}>
        {sourceStage === "chunking" ? "청킹 버전" : "임베딩 버전"}
      </VersionSource>}
      <form id="ret-form" className="form-stack keep" onSubmit={(e) => {
        e.preventDefault();
        run(new FormData(e.currentTarget).get("question").trim());
      }}>
        <div className="query-bar">
          <label htmlFor="ret-question" className="sr-only">질문</label>
          <input id="ret-question" name="question" placeholder="예: 토너 교체 방법" required />
          <Button id="ret-run" type="submit" className="btn btn-primary" busy={busy}
            disabled={usingIndex ? !index || !config : !source}>검색</Button>
        </div>
        <div className="inline-form">
          {usingIndex ? <>
            <label>인덱스 <IndexSelect id="ret-index" items={ready} value={index} onChange={select} required /></label>
            <SearchFields prefix="ret" value={quick} onChange={update} dense={dense} />
            <SaveSettingButton stage="retrieval" config={quick} disabled={!quick.top_k}>검색 설정 저장</SaveSettingButton>
          </> : <>
            {inputNames?.length > 1 && <label>{sourceStage === "chunking" ? "계층" : "임베딩 인덱스"}
              <select value={inputName} onChange={(event) => setInputName(event.target.value)}>
                <option value="">기본값</option>
                {inputNames.map((name) => <option key={name}>{name}</option>)}
              </select></label>}
            <label className="narrow">Top-K<input type="number" value={quick.top_k} min={1} max={500} required
              onChange={(event) => update({ ...saved, top_k: event.target.value })} /></label>
          </>}
        </div>
      </form>
      {usingIndex && !index && <p id="ret-index-empty" className="note">검색하려면 준비된 인덱스가 필요합니다.</p>}
      <Status id="ret-status" error={error || (usingIndex && (indexError || configError))} loading={busy}>{busy && "검색하는 중…"}</Status>
      {result && <section id="ret-result" className="block">
        <div className="block-head"><h2>검색 결과</h2><span className="mono small faint" data-tip={result.trace_id ? `Trace ${result.trace_id}` : undefined}>{hits.length}건 · {fmtMs(result.total_ms)}</span></div>
        {result.source && <div><VersionLink record={result.source} /></div>}
        {hits.length ? <HitList hits={hits} indexVersion={result.index_version} /> : <Empty>검색 결과가 없습니다.</Empty>}
      </section>}
    </section>
    <LabVersions stage="retrieval" active={active} />
    {building && <BuildIndexDialog onClose={() => setBuilding(false)} />}
  </section>;
}
