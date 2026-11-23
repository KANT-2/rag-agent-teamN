import { useEffect, useRef, useState } from "react";
import { ParamForm } from "../components/pipeline/ParamForm.jsx";
import { ArtifactLink, RawData } from "../components/previews.jsx";
import { Button, Row, Status } from "../components/ui.jsx";
import { api, useOpenAIKey, useSession } from "../lib/api.js";
import { useAction } from "../lib/hooks.js";
import { watchJob } from "../lib/jobs.js";
import { catalogMessage, useModels } from "../lib/models.js";
import { operatorIndex, partSummary } from "../lib/pipeline.js";
import { defaultConfig, indexes, operators } from "../lib/resources.js";
import { parseHash } from "../lib/router.js";
import { useStore } from "../lib/store.js";
import { LabHeader, SaveSettingButton } from "./labs/LabControls.jsx";
import { LabVersions, openLabVersion, refreshLabVersions, VersionSource } from "./labs/LabVersions.jsx";
import { saveDataVersion } from "./labs/version-api.js";
import { selectedChunks } from "./labs/embedding-selection.js";
import { SimilarityTable } from "./workbench/WorkResults.jsx";

const LOCAL_MODELS = ["intfloat/multilingual-e5-small", "BAAI/bge-m3"];

async function waitForIndex(resolved, signal, setStatus) {
  const version = resolved.index_version;
  if (resolved.index_status === "ready") return version;
  let jobId;
  if (resolved.index_status !== "building") {
    const job = await api("/indexes", { method: "POST", body: { config: resolved.config, user: "web" }, signal });
    jobId = job.job_id;
    watchJob(jobId);
  }
  while (!signal.aborted) {
    if (jobId) {
      const job = await api(`/jobs/${encodeURIComponent(jobId)}`, { signal });
      if (job.status === "done") return job.result.index_version;
      if (["failed", "cancelled"].includes(job.status)) throw new Error(job.error?.split("\n")[0] || "인덱스 빌드에 실패했습니다.");
      setStatus(job.progress || (job.status === "queued" ? "인덱스 빌드 대기 중입니다." : "문서 전체를 색인하는 중입니다."));
    } else {
      const list = await api("/indexes", { signal });
      const index = list.find((item) => item.index_version === version);
      if (index?.status === "ready") return version;
      if (index?.status !== "building") throw new Error("인덱스 빌드가 중단되었습니다.");
      setStatus("같은 설정의 인덱스 빌드가 진행 중입니다.");
    }
    await new Promise((resolve) => setTimeout(resolve, 2200));
  }
  signal.throwIfAborted();
}

function LiveSearch({ run, base, ops }) {
  const reference = run.candidates.findLast((item) => item.chunk);
  if (!run.question || !reference || !base) return null;
  const config = {
    ...base, ...reference.pipeline, mode: "rag",
    indexes: [{ name: "chunk", level: reference.chunk.level, represent: { op: "text", params: { section_path: false } }, embedder: run.embed }],
  };
  return <LiveSearchPanel {...{ config, run, reference, ops }} />;
}

function LiveSearchPanel({ config, run, reference, ops }) {
  const controller = useRef(null);
  const [status, setStatus] = useState("");
  useEffect(() => () => controller.current?.abort(), []);
  const [search, { busy, result, error }] = useAction(async () => {
    const request = new AbortController();
    controller.current = request;
    const signal = request.signal;
    setStatus("같은 설정의 인덱스를 확인하는 중입니다.");
    const resolved = await api("/config/resolve", { method: "POST", body: { config, scope: "offline" }, signal });
    if (!resolved.ok || !resolved.index_version) throw new Error(resolved.errors?.join(" · ") || "색인할 PDF가 없습니다.");
    const version = await waitForIndex(resolved, signal, setStatus);
    setStatus("검색하는 중…");
    const output = await api("/query", { method: "POST", signal, sendKey: true, body: {
      question: run.question, index_version: version, config: resolved.config, user: "web", generate: false, include_context: true,
    } });
    if (output.error) throw new Error(output.error);
    const hits = output.retrieval || [];
    const selected = new Set(hits.filter((hit) => run.candidates.some((item) => {
      const chunk = item.chunk;
      return item.setup === reference.setup && chunk.level === hit.level && chunk.source_file === hit.source_file
        && chunk.char_start === hit.char_start && chunk.char_end === hit.char_end;
    })).map((hit) => hit.chunk_id));
    setStatus(`인덱스 ${version}`);
    return { output, selected };
  });
  return <section id="embed-live" className="block" aria-labelledby="embed-live-title">
    <h2 id="embed-live-title">이 설정으로 실제 검색</h2>
    <p className="small faint">{[ops.label("parse", config.parse.op), `색인 대상 ${reference.chunk.level}`,
      partSummary(ops, "chunking", config), `${ops.label("embed", run.embed.op)} · ${run.embed.params.model}`].join(" · ")}</p>
    {run.embed.op === "openai" && <p className="field-note">인덱스를 새로 빌드하면 서버의 OpenAI 키를 씁니다.</p>}
    <div className="actions">
      <Button id="embed-live-run" className="btn btn-primary" busy={busy} onClick={search}>색인에서 검색</Button>
      {result && !busy && <>
        {result.output.run_id && <ArtifactLink path={`runs/${result.output.run_id}.json`} label="검색 산출물 보기"
          title="실제 검색 결과" selected={result.selected} />}
      </>}
    </div>
    <Status id="embed-live-status" error={error} loading={busy}>{status}</Status>
    {result && !busy && <p id="embed-live-summary" className="small faint">
      검색 결과 {result.output.retrieval?.length || 0}개 · 미리 본 청크 {result.selected.size}개 · 문맥에 선택된 청크 {result.output.context?.length || 0}개
    </p>}
  </section>;
}

export function Embedding({ active, onAccess }) {
  const { data: catalog, error: catalogError } = operators.use();
  const { data: all = [] } = indexes.use();
  const { data: base } = defaultConfig.use();
  const key = useOpenAIKey();
  const session = useSession();
  const chunks = useStore(selectedChunks);
  const ops = operatorIndex(catalog);
  const [providerDraft, setProvider] = useState("");
  const provider = providerDraft || (ops.info("embed", "sentence_transformers") ? "sentence_transformers" : ops.forSlot("embed")[0]?.name) || "";
  const models = useModels(provider === "openai");
  const [selections, setSelections] = useState({});
  const [custom, setCustom] = useState("");
  const [paramsByModel, setParamsByModel] = useState({});
  const [inputError, setInputError] = useState(null);
  const [version, changeVersion] = useState(0);
  const [chunkVersion, setChunkVersion] = useState(null);
  const [level, setLevel] = useState("");
  const schema = ops.info("embed", provider)?.schema;
  const properties = schema?.properties || {};
  const fromIndexes = all.flatMap((index) => index.pipeline?.indexes?.map((item) => item.embedder).filter(Boolean) || []);
  const modelNames = [...new Set([
    ...(provider === "openai" ? models?.embedding_options || [] : [properties.model?.default]),
    ...(provider === "sentence_transformers" ? LOCAL_MODELS : []),
    ...fromIndexes.filter((embed) => embed.op === provider).map((embed) => embed.params?.model),
  ].filter(Boolean))];
  const chosen = selections[provider] || modelNames[0] || "custom";
  const model = chosen === "custom" ? custom.trim() : chosen;
  const indexed = fromIndexes.find((item) => item.op === provider && item.params?.model === model);
  const paramKey = JSON.stringify([provider, model]);
  const params = paramsByModel[paramKey] || indexed?.params || {};
  const embed = { op: provider, params: {
    ...params, model,
    ...(provider === "sentence_transformers" && !indexed && !/e5-/i.test(model) ? { query_prefix: "", passage_prefix: "" } : {}),
  } };
  const [run, { busy, error, result }] = useAction(async (fields) => {
    const question = fields.get("query").trim();
    const candidates = [...chunks, ...fields.get("texts").split("\n").map((text) => text.trim()).filter(Boolean).map((text) => ({ text }))];
    const texts = candidates.map((item) => item.text);
    if (!model) throw new Error("임베딩 모델을 선택하거나 이름을 입력하세요.");
    if (!texts.length || texts.length > 32 || texts.some((text) => Array.from(text).length > 4000)) {
      throw new Error("텍스트는 1~32개, 각 4,000자 이하입니다.");
    }
    const chunk_sources = chunks.flatMap((item, position) =>
      item.source ? [{ source: item.source, chunk_id: item.chunk.chunk_id, position }] : []);
    const data = await api("/labs/embedding", { method: "POST", sendKey: true,
      body: { texts, embed, query: question || null, chunk_sources } });
    refreshLabVersions("embedding");
    return { data, embed, question, candidates, version, chunks };
  });
  const [saveVersion, saved] = useAction(async () => {
    const result = await saveDataVersion("embedding", { source: chunkVersion, embed, level: level || null });
    refreshLabVersions("embedding");
    if (parseHash().view === "embedding") openLabVersion("embedding", result.record_id, result.kind);
  });
  const current = result?.chunks === chunks ? result : null;
  const scores = current?.data.query_similarity || [];

  return <section id="view-embedding" className="view-section">
    <LabHeader title="임베딩" />
    <LabVersions stage="embedding" active={active} />
    <section id="lab-embedding" className="lab-pane">
      <div className="form-stack">
        <VersionSource stage="chunking" active={active} selected={chunkVersion}
          onSelect={(source) => { setChunkVersion(source); setLevel(""); }}>청킹 버전 선택</VersionSource>
        <div className="actions">
          {chunkVersion?.levels.length > 1 && <label className="inline-label">계층
            <select value={level} onChange={(event) => setLevel(event.target.value)}>
              <option value="">하위 계층</option>
              {chunkVersion.levels.map((name) => <option key={name}>{name}</option>)}
            </select>
          </label>}
          <Button busy={saved.busy} disabled={!chunkVersion || !model || !provider || Boolean(inputError)}
            onClick={saveVersion}>임베딩 버전 저장</Button>
        </div>
      </div>
      <form id="embed-form" className="form-stack keep" onChange={() => changeVersion((n) => n + 1)} onSubmit={(e) => {
        e.preventDefault();
        run(new FormData(e.currentTarget));
      }}>
        <div className="inline-form toolbar">
          <label>공급자<select id="embed-provider" value={provider} onChange={(e) => setProvider(e.target.value)}>
            {ops.forSlot("embed").map(({ name, label }) => <option key={name} value={name}>{label}</option>)}
          </select></label>
          <label className="grow">모델<select id="embed-model" value={chosen}
            onChange={(e) => setSelections({ ...selections, [provider]: e.target.value })}>
            {chosen !== "custom" && !modelNames.includes(chosen) && <option value={chosen}>{chosen}</option>}
            {modelNames.map((name) => <option key={name} value={name}>{name}</option>)}
            {(provider !== "hash" || !modelNames.length) && <option value="custom">직접 입력</option>}
          </select></label>
          {chosen === "custom" && <label className="grow">모델 이름 직접 입력<input id="embed-custom-model" autoComplete="off" required
            value={custom} onChange={(e) => setCustom(e.target.value)} /></label>}
          <Button type="submit" className="btn btn-primary" disabled={!provider} busy={busy}>비교하기</Button>
          <SaveSettingButton stage="embed" config={model && embed}>임베딩 설정 저장</SaveSettingButton>
        </div>
        {provider === "openai" && !key && !session.server_openai && <p className="field-note warn">이 탭에 OpenAI 키가 없습니다. <button
          type="button" className="link-btn" onClick={onAccess}>키 입력</button></p>}
        {provider === "openai" && <p className="field-note" role="status">{catalogMessage(models, "embedding")}</p>}
        <div id="embed-parameters">{schema && <ParamForm key={provider}
          schema={{ ...schema, properties: Object.fromEntries(Object.entries(properties).filter(([name]) => ["dim", "batch_size"].includes(name))) }}
          params={{ ...params, model }} onError={(message) => setInputError(new Error(message))}
          onChange={({ model: _, ...next }) => { setInputError(null); setParamsByModel({ ...paramsByModel, [paramKey]: next }); }} />}</div>
        <label className="field"><span>비교 기준 질문 <span className="faint">· 선택</span></span>
          <input id="embed-query" name="query" maxLength={4000} placeholder="토너 카트리지는 어떻게 교체하나요?" /></label>
        {chunks.length > 0 && <div id="embed-selected">
          <h3 className="sub-label">청킹에서 가져온 조각 {chunks.length}개</h3>
          <ul className="embedding-selection">{chunks.map((item) => <li key={item.chunk.chunk_id}>
            <div><span className="mono small faint">{item.label}</span><p>{item.text.length > 130 ? `${item.text.slice(0, 130)}…` : item.text}</p></div>
            <Button className="btn btn-quiet btn-sm" aria-label={`${item.label} 제거`}
              onClick={() => selectedChunks.set(chunks.filter((chunk) => chunk !== item))}>제거</Button>
          </li>)}</ul>
        </div>}
        <p className="note"><a href="#chunking">청킹에서 텍스트 가져오기</a> · 가져온 청크와 질문으로 실제 검색까지 실행할 수 있습니다.</p>
        <label className="field"><span>직접 입력할 비교 텍스트 <span className="faint">· 한 줄에 하나</span></span>
          <textarea id="embed-texts" name="texts" rows={3} placeholder={"토너 카트리지를 교체하는 절차\n무선 네트워크에 연결하는 절차"} /></label>
      </form>
      <Status id="embed-status" error={saved.error || error || inputError || catalogError}
        loading={busy || saved.busy}>{(busy || saved.busy) && "계산하는 중…"}</Status>
      {current && !busy && <section id="embed-result" className="block">
        <div className="block-head"><h2>{scores.length ? "질문과 가까운 순서" : "텍스트 간 코사인 유사도"}</h2>
          <span className="mono small faint">{current.data.model} · {current.data.dim}차원</span></div>
        {scores.length > 0 && <ol id="embed-ranking" className="rows">{scores.map((score, index) => ({ score, index }))
          .sort((a, b) => b.score - a.score).map(({ score, index }, rank) => <Row key={index} rank={rank + 1}
            title={`T${index + 1} · ${current.candidates[index].label || current.candidates[index].text.slice(0, 72)}`}
            aside={<span className="mono">{score.toFixed(3)}</span>} body={current.candidates[index].label && current.candidates[index].text.slice(0, 180)} />)}</ol>}
        <details key={scores.length} className="details-block" open={!scores.length}><summary>텍스트끼리 비교</summary>
          <SimilarityTable labels={current.candidates.map((_, index) => `T${index + 1}`)} similarity={current.data.similarity} /></details>
        <RawData summary="벡터 앞 8차원" data={current.data.vectors.map((vector, index) => ({
          text: `T${index + 1}`, head8: vector.slice(0, 8).map((value) => Number(value.toFixed(5))),
        }))} />
      </section>}
      {current && !busy && current.version === version && <LiveSearch run={current} base={base} ops={ops} />}
    </section>
  </section>;
}
