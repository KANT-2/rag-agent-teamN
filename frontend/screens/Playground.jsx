import { useEffect, useRef, useState } from "react";
import { Modal } from "../components/Modal.jsx";
import { IndexSelect, quickSearch, supportsDense } from "../components/SearchSettings.jsx";
import { Waterfall, timingsToStages } from "../components/charts.jsx";
import { PipelineEditor } from "../components/pipeline/PipelineEditor.jsx";
import { HitList, RawData, usePreview } from "../components/previews.jsx";
import { Button, Empty, ModelOptions, Status, StatusTag, Tag } from "../components/ui.jsx";
import { api, isAbort, useOpenAIKey, useSession } from "../lib/api.js";
import { cacheSummaryText, fmtMs, fmtTime } from "../lib/format.js";
import { useAction, useAsync, useCompactLayout } from "../lib/hooks.js";
import { MODE_LABELS, indexLabel, llmLabel, postLabel, retrievalLabel } from "../lib/labels.js";
import { catalogMessage, useModels } from "../lib/models.js";
import { OFFLINE_PARTS, ONLINE_PARTS, newStep, operatorIndex } from "../lib/pipeline.js";
import { defaultConfig, documents, indexes, operators } from "../lib/resources.js";
import { href, useRoute } from "../lib/router.js";
import { readStorage, writeStorage } from "../lib/store.js";
import { BuildIndexDialog } from "./BuildIndexDialog.jsx";
import { SaveSettingButton } from "./labs/LabControls.jsx";

const PREF_KEY = "rag-lab-prefs";
const RANGE_ERROR = "Top-K는 1~500, 문맥 Top-K는 1~50 사이 정수입니다.";

function fromConfig(config) {
  const quick = quickSearch(config);
  return {
    "pg-method": quick.method, "pg-topk": quick.top_k, "pg-model-filter": quick.model_filter,
    "pg-rerank": quick.rerank, "pg-ctx-topk": config.context?.params?.top_k ?? 5,
    "pg-mode": config.mode || "rag", "pg-provider": config.generation.op, "pg-model": config.generation.params?.model || "",
  };
}

function PipelineDialog({ config, base, index, onApply, onClose }) {
  const [draft, setDraft] = useState(config);
  const [apply, state] = useAction(async () => {
    const outcome = await api("/config/resolve", { method: "POST", body: { config: draft, index_version: index || null } });
    if (!outcome.ok) throw new Error(outcome.errors.join(" · "));
    onApply(outcome.config);
  });
  return <Modal id="pg-pipeline-panel" open onClose={onClose} title="검색·생성 단계 편집"
    footer={<>
      <Button id="pg-adv-reset" className="btn btn-quiet" onClick={() => setDraft(base)}>기본값으로</Button>
      <Button className="btn btn-quiet" onClick={onClose}>취소</Button>
      <Button className="btn btn-primary" busy={state.busy} onClick={apply}>적용</Button>
    </>}>
    <PipelineEditor value={draft} onChange={setDraft} parts={[...OFFLINE_PARTS, ...ONLINE_PARTS]}
      locked={index ? OFFLINE_PARTS : []} indexVersion={index} lockNote="고른 인덱스를 따릅니다." open={["retrieval", "post"]} />
    <Status id="pg-pipeline-status" error={state.error} />
  </Modal>;
}

function GoldPicker({ files, pages, setPages, onError }) {
  const [file, setFile] = useState("");
  const [value, setValue] = useState("");
  const input = useRef(null);
  const doc = file || files[0] || "";
  function add() {
    const page = Number(value);
    if (!doc || !Number.isSafeInteger(page) || page < 1) {
      onError(new Error("문서와 1 이상의 쪽 번호를 입력하세요."));
      input.current.focus();
      return;
    }
    if (!pages.some(([name, number]) => name === doc && number === page)) setPages([...pages, [doc, page]]);
    setValue("");
    onError(null);
    input.current.focus();
  }
  return <div id="pg-gold-wrap" className="gold-picker">
    <span className="field-label">답변에 쓸 쪽</span>
    <div className="gold-add">
      <label htmlFor="pg-gold-doc" className="sr-only">문서</label>
      <select id="pg-gold-doc" value={doc} onChange={(e) => setFile(e.target.value)}>
        {files.map((name) => <option key={name} value={name}>{name}</option>)}
      </select>
      <label htmlFor="pg-gold-page" className="sr-only">PDF 쪽</label>
      <input ref={input} id="pg-gold-page" type="number" min={1} placeholder="쪽" value={value} onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
      <Button id="pg-gold-add" className="btn btn-sm" onClick={add}>추가</Button>
    </div>
    <ul id="pg-gold-list" className="gold-list" aria-label="추가한 쪽">{pages.map(([name, page], i) => <li key={`${name}-${page}`}>
      <span title={`${name} ${page}쪽`}>{name.replace(/\.pdf$/i, "")} · p.{page}</span>
      <Button className="btn btn-quiet btn-sm" aria-label={`${name} ${page}쪽 빼기`}
        onClick={() => setPages(pages.filter((_, index) => index !== i))}>×</Button>
    </li>)}</ul>
  </div>;
}

function QueryResult({ result, all }) {
  const preview = usePreview();
  const cache = cacheSummaryText(result.cache);
  const context = Array.isArray(result.context) ? result.context : result.context?.included || [];
  const passages = new Map(context.map((item) => [item.chunk_id, item.text]));
  const hits = result.retrieval || [];
  return <div id="pg-result" className="result-stack">
    <section className="answer-section">
      <div className="block-head">
        <div id="pg-result-tags" className="meta-line">
          <Tag>총 {fmtMs(result.total_ms)}</Tag>
          {cache && <Tag className={Object.values(result.cache).some((item) => item.hit) ? "cache-tag" : ""}>{cache}</Tag>}
          {result.index_version && all.length > 1 && <Tag data-tip={result.index_version}>
            {indexLabel(all.find((item) => item.index_version === result.index_version), all)}</Tag>}
          {result.generation && <><Tag>{llmLabel(result.generation)}</Tag>
            <Tag>{result.generation.input_tokens ?? 0} → {result.generation.output_tokens ?? 0} tok</Tag></>}
        </div>
        {result.trace_id && <a id="pg-open-trace-btn" className="btn btn-sm" href={href("traces", { trace: result.trace_id })}
          data-tip={`실행 ${result.run_id}\nTrace ${result.trace_id}`}>Trace 열기</a>}
      </div>
      <pre id="pg-answer" className="answer-box">{result.error ? `오류: ${result.error}` : result.final_answer || result.generation?.answer || "(답변 생성 안 함)"}</pre>
      {result.validation && <>
        <div id="pg-validation-box" className="validation-strip"><StatusTag status={result.validation.status} />
          <span>{result.validation.notes?.join(" · ")}</span></div>
        <div id="pg-citations-list" className="citation-list">{(result.validation.citations || []).map((citation, i) =>
          <button type="button" key={i} className={`cite-chip${citation.exists_in_context ? "" : " invalid"}`} aria-haspopup="dialog"
            onClick={() => preview({ kind: "pdf", file: citation.source_file, page: citation.pdf_page, passage: passages.get(citation.chunk_id) })}>
            {citation.source_file ? `${citation.source_file} p.${citation.pdf_page ?? "?"}` : "출처 정보 없음"}
          </button>)}</div>
      </>}
    </section>
    <div className="two-col wide-left">
      <section className="block">
        <div className="block-head"><h2>검색 결과</h2><span className="mono small faint">{hits.length}건</span></div>
        {hits.length ? <HitList hits={hits} indexVersion={result.index_version} /> : <Empty>검색 결과가 없습니다.</Empty>}
      </section>
      <section className="block">
        <div className="block-head"><h2>단계별 시간</h2></div>
        <Waterfall stages={timingsToStages(result.stage_timings_ms, result.cache)} />
        <RawData summary={`문맥 청크 (${context.length})`} data={context} />
        <RawData summary="프롬프트" data={result.messages || []} />
      </section>
    </div>
  </div>;
}

export function Playground({ active, onAccess }) {
  const { params } = useRoute();
  const { data: base, error: baseError } = defaultConfig.use();
  const { data: all = [], error: indexError } = indexes.use();
  const { data: files = [] } = documents.use();
  const { data: catalog } = operators.use();
  const ops = operatorIndex(catalog);
  const key = useOpenAIKey();
  const sess = useSession();
  const compact = useCompactLayout();
  const [prefs, setPrefs] = useState(() => readStorage(localStorage, PREF_KEY, {}));
  const [question, setQuestion] = useState("");
  const [customConfig, setCustomConfig] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(!compact);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState("");
  const [inputError, setInputError] = useState(null);
  const [pages, setPages] = useState([]);
  const [elapsed, setElapsed] = useState(null);
  const controller = useRef(null);
  const input = useRef(null);
  const previousLink = useRef(null);

  const ready = all.filter((item) => item.status === "ready");
  const linkedIndex = params.get("index");
  const linkedQuestion = params.get("q");
  const selection = ready.find((item) => item.index_version === prefs["pg-index"]) || ready[0];
  const index = selection?.index_version || "";
  const dense = supportsDense(selection);
  const draft = customConfig || base;
  const bound = useAsync((signal) => api("/config/resolve", { method: "POST", signal, body: { config: draft, index_version: index } }),
    [draft, index], { enabled: Boolean(active && draft && index), keep: false });
  const config = bound.data?.config || draft;
  const fields = {
    ...(config ? fromConfig(config) : {}), "pg-provider": key || sess.server_openai ? config?.generation.op || "mock" : "mock",
    "pg-cache": base?.cache.enabled !== false, "pg-generate": true, "pg-user": "web", ...prefs,
  };
  if (!dense && fields["pg-method"] !== "custom") fields["pg-method"] = "bm25";
  const modelOptions = useModels(active && fields["pg-provider"] === "openai");

  function update(values) {
    setPrefs((prior) => {
      const next = { ...prior, ...values };
      writeStorage(localStorage, PREF_KEY, next);
      return next;
    });
  }

  useEffect(() => {
    if (!active) { previousLink.current = null; return; }
    if (!linkedIndex && linkedQuestion === null) { previousLink.current = null; return; }
    const link = JSON.stringify([linkedIndex, linkedQuestion]);
    if (previousLink.current === link) return;
    if (linkedIndex && !ready.some((item) => item.index_version === linkedIndex)) return;
    previousLink.current = link;
    if (linkedIndex) update({ "pg-index": linkedIndex, "pg-generate": true });
    if (linkedQuestion !== null) setQuestion(linkedQuestion);
  }, [active, linkedIndex, linkedQuestion, all]);
  useEffect(() => { setSettingsOpen(!compact); }, [compact]);
  useEffect(() => () => controller.current?.abort(), []);

  const answerConfig = config && {
    context: { ...config.context, params: { ...config.context.params, top_k: Number(fields["pg-ctx-topk"]) } },
    prompt: config.prompt,
    generation: { op: fields["pg-provider"], params: {
      ...(fields["pg-provider"] === config.generation.op ? config.generation.params
        : newStep(ops, "generate", fields["pg-provider"])?.params),
      model: String(fields["pg-model"] || "").trim(),
    } },
    validation: config.validation,
  };
  const [run, { busy, error, result }] = useAction(async () => {
    if (!question.trim()) { input.current.focus(); throw new Error("질문을 입력하세요."); }
    if (!index) throw new Error("실행할 인덱스 버전을 선택하세요.");
    const mode = fields["pg-mode"];
    if (mode === "gold_context" && !pages.length) throw new Error("답변에 쓸 쪽을 추가하세요.");
    const top = Number(fields["pg-topk"]);
    const contextTop = Number(fields["pg-ctx-topk"]);
    if (!Number.isInteger(top) || top < 1 || top > 500 || !Number.isInteger(contextTop) || contextTop < 1 || contextTop > 50) {
      throw new Error(RANGE_ERROR);
    }
    if (compact) setSettingsOpen(false);
    const request = new AbortController();
    controller.current = request;
    const started = Date.now();
    setElapsed(0);
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 500);
    try {
      const response = await api("/query", { method: "POST", sendKey: true, signal: request.signal, body: {
        question: question.trim(), index_version: index, user: fields["pg-user"].trim() || "web",
        config: { ...config, ...answerConfig, mode, cache: { ...config.cache, enabled: fields["pg-cache"] } },
        quick: { top_k: top, rerank: fields["pg-rerank"], model_filter: fields["pg-model-filter"],
          ...(fields["pg-method"] === "custom" ? {} : { method: fields["pg-method"] }) },
        generate: fields["pg-generate"], ...(mode === "gold_context" ? { gold_pages: pages } : {}),
      } });
      setNotice((response.config_notes || []).join(" "));
      return response;
    } catch (failure) {
      if (isAbort(failure)) {
        setNotice("취소했습니다. 서버에서 끝난 실행은 Trace에 남습니다.");
        return result;
      }
      throw failure;
    } finally {
      clearInterval(timer);
      setElapsed(null);
    }
  });

  const field = (id) => ({ id, value: fields[id] ?? "", onChange: (e) => update({ [id]: e.target.value }) });
  const check = (id) => ({ id, type: "checkbox", checked: Boolean(fields[id]), onChange: (e) => update({ [id]: e.target.checked }) });
  return <section id="view-playground" className="view-section">
    <header className="page-head"><h1 tabIndex={-1}>질의 실행</h1><div className="actions">
      <Button id="pg-refresh-meta" className="btn btn-quiet" onClick={() => { indexes.reload(); defaultConfig.reload(); documents.reload(); bound.reload(); }}>설정 다시 불러오기</Button>
      <Button id="pg-open-build" onClick={() => setDialog("build")}>인덱스 빌드…</Button>
    </div></header>
    <Status id="pg-status" error={inputError || error || baseError || indexError || bound.error ||
      (bound.data?.ok === false ? new Error(bound.data.errors.join(" · ")) : null) ||
      (result?.error ? new Error(`실행 오류: ${result.error}`) : null)}>
      {notice}
    </Status>
    {!index && <p id="pg-noindex" className="notice">{all.some((item) => item.status === "building") ? "인덱스를 빌드하는 중입니다." : "준비된 인덱스가 없습니다."}
      {" "}<button type="button" className="link-btn" onClick={() => setDialog("build")}>인덱스 빌드…</button></p>}
    <div className="pg-layout">
      <div className="query-bar big pg-query keep">
        <label htmlFor="pg-question" className="sr-only">질문</label>
        <input ref={input} id="pg-question" form="pg-form" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="예: 토너 교체 방법" required />
        <Button id="pg-submit" form="pg-form" type="submit" className="btn btn-primary" busy={busy} disabled={!config || !index}>실행</Button>
      </div>
      <details id="pg-settings-panel" className="pg-settings-panel" open={settingsOpen} onToggle={(e) => setSettingsOpen(e.currentTarget.open)}>
        <summary>실행 설정</summary>
        <form id="pg-form" className="pg-settings" aria-label="실행 설정" noValidate onSubmit={(e) => {
          e.preventDefault(); setNotice(""); setInputError(null); if (!busy && config) run();
        }}>
          <label>인덱스 <IndexSelect id="pg-index" items={ready} value={index} onChange={(value) => update({ "pg-index": value })} /></label>
          {selection && <p id="pg-index-note" className="field-note" data-tip={index}>
            {indexLabel(selection, all)} · {(selection.chunk_count || 0).toLocaleString("ko")}청크 · {fmtTime(selection.created_at)} 빌드
          </p>}
          <label>검색 방식<select {...field("pg-method")}>
            <option value="dense" disabled={!dense}>벡터 (Dense)</option><option value="bm25">BM25</option>
            <option value="hybrid" disabled={!dense}>하이브리드 (RRF)</option>
            {fields["pg-method"] === "custom" && <option value="custom">단계 편집대로</option>}
          </select></label>
          <div className="pair">
            <label>Top-K<input type="number" min={1} max={500} {...field("pg-topk")} /></label>
            <label>문맥 Top-K<input type="number" min={1} max={50} {...field("pg-ctx-topk")} /></label>
          </div>
          <label className="checkbox-label"><input {...check("pg-model-filter")} /> 모델명 필터</label>
          <label className="checkbox-label"><input {...check("pg-rerank")} /> Rerank</label>
          <label className="checkbox-label"><input {...check("pg-cache")} /> 캐시 사용</label>
          <hr className="rule" />
          <label className="checkbox-label"><input {...check("pg-generate")} /> 답변 생성</label>
          <fieldset id="pg-gen-fields" className="pg-gen-fields" disabled={!fields["pg-generate"]}>
            <label>생성 모드<select {...field("pg-mode")}>
              {Object.entries(MODE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></label>
            {fields["pg-mode"] === "gold_context" && <GoldPicker files={files} pages={pages} setPages={setPages} onError={setInputError} />}
            <label>LLM<select {...field("pg-provider")} onChange={(e) => {
              const provider = e.target.value;
              update({ "pg-provider": provider, "pg-model": provider === config?.generation.op ? config.generation.params.model : (ops.info("generate", provider)?.schema.properties.model?.default || "") });
            }}>{ops.forSlot("generate").map((op) => <option key={op.name} value={op.name}>{op.label}</option>)}</select></label>
            {fields["pg-provider"] === "openai" && !key && !sess.server_openai && <p className="field-note warn">이 탭에 OpenAI 키가 없습니다. <button
              type="button" className="link-btn" onClick={onAccess}>키 입력</button></p>}
            <label>모델명<input {...field("pg-model")} placeholder="서버 기본값" autoComplete="off"
              list={fields["pg-provider"] === "openai" ? "pg-model-options" : undefined} /></label>
            {fields["pg-provider"] === "openai" && <><ModelOptions id="pg-model-options" data={modelOptions} />
              <p className="field-note">{catalogMessage(modelOptions)}</p></>}
            <SaveSettingButton stage="answer" config={answerConfig} className="btn btn-sm">답변 설정 저장</SaveSettingButton>
          </fieldset>
          {!sess.google_user && <label>실행자<input {...field("pg-user")} /></label>}
          <div className="adv-pipeline">
            <Button id="pg-pipeline-open" className="btn btn-sm" disabled={!config || !catalog} onClick={() => setDialog("pipeline")}>검색·생성 단계 편집…</Button>
            {config?.retrieval.length > 1 && <p className="field-note">빠른 설정은 마지막 검색 단계에만 적용됩니다.</p>}
            {config && <p id="pg-adv-summary" className="field-note">{[
              `검색 ${retrievalLabel(config)}`, `후처리 ${postLabel(config)}`,
              `문맥 ${ops.label("context", config.context.op)}`, `프롬프트 ${config.prompt.params?.version || config.prompt.op}`, ...(bound.data?.notes || []),
            ].join(" · ")}</p>}
          </div>
        </form>
      </details>
      <div className="pg-main">
        {elapsed !== null && <div id="pg-pending" className="pending keep" role="status">
          <span>실행 중 · {elapsed}초 지남</span><Button id="pg-cancel" className="btn btn-quiet btn-sm" onClick={() => controller.current?.abort()}>취소</Button>
        </div>}
        {result ? <QueryResult result={result} all={all} /> : <Empty>실행 결과 없음</Empty>}
      </div>
    </div>
    {dialog === "build" && <BuildIndexDialog onClose={() => setDialog(null)} onQueued={() => setNotice("인덱스 빌드를 대기열에 추가했습니다.")} />}
    {dialog === "pipeline" && <PipelineDialog config={config} base={base} index={index} onClose={() => setDialog(null)} onApply={(next) => {
      setCustomConfig(next); update(fromConfig(next)); setDialog(null); setNotice("검색·생성 단계를 적용했습니다.");
    }} />}
  </section>;
}
