import { OFFLINE_PARTS, ONLINE_PARTS, buildPipelineEditor, ensureOperators, loadPresets, opLabel, presetSelect } from "./pipeline.js";
import { PREF_FIELDS, buildIndexCacheForm, cacheSummaryText, ensureConfigSchema, pdfLink, restorePrefs, watchJob } from "./overview.js";
import { apiRequest, closeModal, compactLayout, el, ensureIndexes, fmtMs, fmtTime, h, hasServerOpenAI, hitRow, indexLabel, llmLabel, makeTag, manyIndexes, mixedMethods, navigate, openModal, openaiApiKey, parseHash, postLabel, qs, renderWaterfall, retrievalLabel, setImage, setStatus, state, statusLabel, timingsToStages, viewEl, whileLoading } from "./browser.js";
import { populateDocSelect, syncEmbeddingModels } from "./data.js";
import { vectorSourceFacts } from "./artifacts.js";

/* ============================================================================
 * 2. RAG PLAYGROUND (GET /api/indexes, /api/config/default, POST /api/query)
 * ========================================================================== */
async function initPlayground(force = false) {
  const { params } = parseHash();
  const requestedIndex = params.get("index");
  if (!force && state.pgEditor && state.defaultConfig && state.indexes.length && !requestedIndex) return;
  setStatus("pg-status", "인덱스와 기본 설정을 불러오는 중입니다.", "loading");
  try {
    const [indexes, defaultCfg, docs] = await Promise.all([
      apiRequest("/indexes"),
      apiRequest("/config/default"),
      apiRequest("/documents").catch(() => []),
    ]);
    state.indexes = indexes;
    state.defaultConfig = defaultCfg;
    state.documents = docs;
    populateDocSelect("pg-gold-doc", docs);
    populateIndexSelect("pg-index", indexes);
    populateIndexSelect("ret-index", indexes);

    syncQuickFromConfig(defaultCfg);
    el("pg-provider").value = openaiApiKey ? (defaultCfg.generation?.op === "mock" ? "mock" : "openai") : "mock";
    el("pg-cache").checked = defaultCfg.cache?.enabled !== false;
    restorePrefs(PREF_FIELDS.filter((id) => id.startsWith("pg-") && id !== "pg-b-user"));
    let queryConfig = state.pgConfig || defaultCfg;
    const linkedIndex = indexes.find((item) => item.index_version === requestedIndex && item.status === "ready");
    if (linkedIndex) {
      el("pg-index").value = requestedIndex;
      const generationModel = el("pg-model").value;
      const resolved = await apiRequest("/config/resolve", { method: "POST",
        body: { config: { ...defaultCfg, ...linkedIndex.pipeline, mode: "rag" }, scope: "offline" } });
      if (!resolved.ok) throw new Error(resolved.errors.join(" · "));
      queryConfig = resolved.config;
      syncQuickFromConfig(queryConfig);
      el("pg-model").value = generationModel;
      el("pg-generate").checked = true;
      if (params.has("q")) el("pg-question").value = params.get("q");
    }
    await ensureOperators();
    if (!state.pgEditor) {
      state.pgEditor = buildPipelineEditor(el("pg-pipeline"), {
        parts: [...OFFLINE_PARTS, ...ONLINE_PARTS], lockedParts: OFFLINE_PARTS, open: ["retrieval", "post"],
        lockNote: "고른 인덱스를 따릅니다. 바꾸려면 '새 인덱스 빌드'로 다른 인덱스를 만드세요.",
      });
    }
    await bindPlaygroundConfig(queryConfig);
    el("pg-gold-wrap").hidden = el("pg-mode").value !== "gold_context";
    syncGenerateFields();
    updateIndexNote();
    syncPlaygroundModels();

    // 고를 수 있는 인덱스가 없으면 바로 빌드로 이어 준다
    const ready = indexes.some((i) => i.status === "ready");
    const building = indexes.some((i) => i.status === "building");
    el("pg-noindex").hidden = ready;
    el("pg-noindex-text").textContent = building
      ? "인덱스를 빌드하는 중입니다. 끝나면 알림이 뜨고 여기서 바로 고를 수 있습니다."
      : "준비된 인덱스가 없습니다. 질의를 실행하려면 먼저 인덱스를 빌드하세요.";
    setStatus("pg-status");
  } catch (err) {
    setStatus("pg-status", err.message, "error");
  }
}

function populateIndexSelect(selectId, indexes) {
  const sel = el(selectId);
  if (!sel) return;
  const prev = sel.value;
  if (!indexes.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "인덱스 없음";
    sel.replaceChildren(opt);
    return;
  }
  sel.replaceChildren(...indexes.map((idx) => {
    const opt = document.createElement("option");
    opt.value = idx.index_version;
    opt.textContent = `${indexLabel(idx.index_version).replace(/multilingual-/g, "")}${idx.status === "ready" ? "" : ` (${statusLabel(idx.status)})`}`;
    opt.title = idx.index_version;
    return opt;
  }));
  if (prev && indexes.some((i) => i.index_version === prev)) {
    sel.value = prev;
  } else {
    const ready = indexes.find((i) => i.status === "ready");
    if (ready) sel.value = ready.index_version;
  }
  updateIndexNote();
}

/* 질의 실행 설정: 단계 편집기(state.pgConfig)가 기준이고, 왼쪽 빠른 조정은 마지막 검색 단계·후처리에 덮어쓴다 */

/** 마지막 검색 단계의 검색기 조합 → 빠른 조정의 '검색 방식' */
export function quickMethod(cfg) {
  const st = cfg?.retrieval?.slice?.(-1)[0];
  if (!st) return "dense";
  const ops = st.retrievers.map((r) => r.op).sort().join("+");
  return { dense: "dense", bm25: "bm25", "bm25+dense": "hybrid" }[ops] || "custom";
}

function syncQuickFromConfig(cfg) {
  if (!cfg?.retrieval) return;
  const method = quickMethod(cfg);
  const sel = el("pg-method");
  let custom = [...sel.options].find((o) => o.value === "custom");
  if (method === "custom" && !custom) sel.append(custom = h("option", { value: "custom", text: "단계 편집대로" }));
  if (custom) custom.hidden = method !== "custom";
  sel.value = method;
  const st = cfg.retrieval.slice(-1)[0];
  const rerank = cfg.post.find((s) => s.op === "rerank");
  el("pg-topk").value = rerank?.params?.top_k || st.top_k;
  el("pg-rerank").checked = Boolean(rerank);
  el("pg-model-filter").checked = st.use_model_filter !== false;
  el("pg-ctx-topk").value = cfg.context?.params?.top_k ?? 5;
  el("pg-mode").value = cfg.mode || "rag";
  el("pg-model").value = cfg.generation?.params?.model || "";
}

/** 설정을 고른 인덱스에 맞춘다 (인덱스 부분 = 인덱스의 것, 검색 단계가 안 맞으면 서버가 맞춰 준다) */
async function bindPlaygroundConfig(cfg) {
  const iv = el("pg-index").value;
  state.pgConfig = cfg;
  if (!iv) return updateAdvancedSummary();
  const req = (state.pgBindReq = (state.pgBindReq || 0) + 1);
  try {
    const res = await apiRequest("/config/resolve", { method: "POST", body: { config: cfg, index_version: iv } });
    if (req !== state.pgBindReq) return;
    if (res.ok) {
      state.pgConfig = res.config;
      state.pgConfigNotes = res.notes || [];
      if (res.notes?.length) syncQuickFromConfig(res.config);
    } else {
      state.pgConfigNotes = res.errors;
    }
  } catch (err) {
    state.pgConfigNotes = [err.message];
  }
  updateAdvancedSummary();
}

function updateAdvancedSummary() {
  const cfg = state.pgConfig;
  if (!cfg?.retrieval || !Array.isArray(cfg.retrieval)) return;
  el("pg-adv-summary").textContent = [`검색 ${retrievalLabel(cfg)}`, `후처리 ${postLabel(cfg)}`,
    `문맥 ${opLabel("context", cfg.context.op)}`, `프롬프트 ${cfg.prompt.params?.version || cfg.prompt.op}`,
    ...(state.pgConfigNotes || [])].join(" · ");
  const note = el("pg-quick-note");
  if (note) {
    const multi = cfg.retrieval.length > 1;
    const custom = quickMethod(cfg) === "custom";
    note.textContent = custom
      ? "단계 편집기 검색 방식을 유지하며, 왼쪽 Top-K·Rerank·필터만 마지막 단계에 적용됩니다."
      : multi
        ? `다단계 검색(${cfg.retrieval.length}단계) 중 마지막 단계에 왼쪽 빠른 설정이 덮어쓰기됩니다.`
        : "왼쪽 빠른 설정(방식·Top-K·Rerank·필터)이 검색 단계에 덮어쓰기됩니다.";
  }
}

async function openPlaygroundPipeline() {
  if (!state.pgEditor) return;
  state.pgEditor.bindIndex(el("pg-index").value || null);
  state.pgEditor.set(state.pgConfig || state.defaultConfig);
  setStatus("pg-pipeline-status");
  openModal("pg-pipeline-panel");
}

async function applyPlaygroundPipeline() {
  const res = await state.pgEditor.resolve();
  if (!res) return;
  if (!res.ok) {
    setStatus("pg-pipeline-status", `설정을 확인하세요 · ${res.errors.join(" · ")}`, "error");
    return;
  }
  state.pgConfig = res.config;
  state.pgConfigNotes = res.notes || [];
  syncQuickFromConfig(res.config);
  updateAdvancedSummary();
  closeModal("pg-pipeline-panel");
  setStatus("pg-status", "검색·생성 단계를 적용했습니다. 왼쪽 빠른 조정도 그 설정에 맞췄습니다.");
}

function updateIndexNote() {
  const note = el("pg-index-note");
  const idx = state.indexes.find((i) => i.index_version === el("pg-index").value);
  note.textContent = idx ? `${indexLabel(idx.index_version)} · ${(idx.chunk_count ?? 0).toLocaleString("ko")}청크 · ${fmtTime(idx.created_at)} 빌드` : "";
  note.setAttribute("data-tip", idx?.index_version || "");
}

function syncGenerateFields() {
  const fields = el("pg-gen-fields");
  if (fields) fields.disabled = !el("pg-generate").checked;
}

function updateOpenAINotes() {
  const noKey = !openaiApiKey && !hasServerOpenAI();
  el("pg-openai-note").hidden = !(noKey && el("pg-provider").value === "openai");
  el("embed-openai-note").hidden = !(noKey && el("embed-provider").value === "openai");
  renderModelCatalogNotes();
}

const modelCatalog = { data: null, until: 0, pending: null, controller: null };

function modelCatalogMessage(data, kind) {
  if (!data) return "OpenAI 모델 목록을 불러오는 중입니다.";
  if (data.status === "key_required") return "OpenAI API 키를 등록하면 모델을 고를 수 있습니다.";
  if (data.status === "denied") return "현재 OpenAI 키로 모델 목록에 접근할 수 없습니다.";
  if (data.status !== "ok") return "OpenAI 모델 목록을 불러오지 못했습니다. 모델명을 직접 입력할 수 있습니다.";
  const options = kind === "embedding" ? data.embedding_options : data.options;
  return options.length ? "" : "이 키로 조회된 모델이 없습니다. 모델명을 직접 입력할 수 있습니다.";
}

function renderModelCatalogNotes() {
  for (const [id, kind, provider] of [["pg-model-note", "generation", "pg-provider"], ["embed-model-note", "embedding", "embed-provider"]]) {
    const note = el(id);
    note.textContent = modelCatalogMessage(modelCatalog.data, kind);
    note.hidden = el(provider).value !== "openai" || !note.textContent;
  }
  for (const note of document.querySelectorAll("[data-model-catalog-note]")) {
    note.textContent = modelCatalogMessage(modelCatalog.data, note.dataset.modelCatalogNote);
    note.hidden = !note.textContent;
  }
  const data = modelCatalog.data;
  const message = data?.status === "ok"
    ? data.stale ? `갱신에 실패했습니다. ${fmtTime(data.fetched_at)}에 조회한 목록을 표시합니다.`
      : `최근 갱신 ${fmtTime(data.fetched_at)} · 만료 ${fmtTime(data.expires_at)}`
    : modelCatalogMessage(data, "generation");
  setStatus("openai-model-cache-status", message, data?.stale || data?.status === "denied" ? "error" : "");
}

function showOpenAIModelCatalog() {
  const data = modelCatalog.data;
  for (const [kind, options] of [["generation", data?.options], ["embedding", data?.embedding_options]]) {
    el(`openai-${kind}-models`).replaceChildren(...(options || []).map((model) => h("option", { value: model })));
  }
  el("pg-model").placeholder = data?.default ? `서버 기본값 (${data.default})` : "서버 기본값";
  if (el("embed-provider").value === "openai") syncEmbeddingModels(false);
  renderModelCatalogNotes();
}

function loadOpenAIModels({ refresh = false } = {}) {
  if (!refresh && modelCatalog.pending) return modelCatalog.pending;
  if (!refresh && modelCatalog.data && Date.now() < modelCatalog.until) return Promise.resolve(modelCatalog.data);
  modelCatalog.controller?.abort();
  const controller = new AbortController();
  modelCatalog.controller = controller;
  modelCatalog.pending = apiRequest(refresh ? "/llm/models/refresh" : "/llm/models", {
    method: refresh ? "POST" : "GET", sendOpenAI: true, signal: controller.signal,
  })
    .catch(() => ({ status: "unavailable", options: [], embedding_options: [] }))
    .then((data) => {
      if (modelCatalog.controller === controller) {
        modelCatalog.data = data;
        modelCatalog.until = data.status === "ok" && !data.stale ? Date.parse(data.expires_at) : Date.now() + 5_000;
        showOpenAIModelCatalog();
      }
      return data;
    }).finally(() => {
      if (modelCatalog.controller === controller) modelCatalog.pending = null;
    });
  return modelCatalog.pending;
}

function invalidateOpenAIModels() {
  modelCatalog.controller?.abort();
  Object.assign(modelCatalog, { data: null, until: 0, pending: null, controller: null });
  showOpenAIModelCatalog();
  if (el("access").open || el("pg-provider").value === "openai" || el("embed-provider").value === "openai"
      || document.querySelector("[data-model-catalog-note]")) loadOpenAIModels();
}

function syncPlaygroundModels() {
  if (el("pg-provider").value === "openai") {
    el("pg-model").setAttribute("list", "openai-generation-models");
    loadOpenAIModels();
  } else {
    el("pg-model").removeAttribute("list");
  }
  updateOpenAINotes();
}

function playgroundAnswerSetting(cfg) {
  return {
    context: { ...cfg.context, params: { ...(cfg.context?.params || {}), top_k: Number(el("pg-ctx-topk").value) } },
    prompt: cfg.prompt,
    generation: { op: el("pg-provider").value, params: { ...(cfg.generation?.params || {}), model: el("pg-model").value.trim() } },
    validation: cfg.validation,
  };
}

function renderGoldPages() {
  el("pg-gold-list").replaceChildren(...state.goldPages.map((g, i) => h("li", {},
    h("span", { text: `${g.doc.replace(/\.pdf$/i, "")} · p.${g.page}`, title: `${g.doc} ${g.page}쪽` }),
    h("button", { type: "button", class: "btn btn-quiet btn-sm", "aria-label": `${g.doc} ${g.page}쪽 빼기`, text: "×",
      onclick: () => { state.goldPages.splice(i, 1); renderGoldPages(); } }))));
}

function addGoldPage() {
  const doc = el("pg-gold-doc").value;
  const page = Number(el("pg-gold-page").value);
  if (!doc || !Number.isInteger(page) || page < 1) {
    setStatus("pg-status", "문서와 1 이상의 쪽 번호를 입력하세요.", "error");
    el("pg-gold-page").focus();
    return;
  }
  if (!state.goldPages.some((g) => g.doc === doc && g.page === page)) state.goldPages.push({ doc, page });
  el("pg-gold-page").value = "";
  setStatus("pg-status");
  renderGoldPages();
  el("pg-gold-page").focus();
}

async function runPlaygroundQuery(event) {
  event.preventDefault();
  const question = el("pg-question").value.trim();
  const indexVersion = el("pg-index").value;
  if (!question) {
    setStatus("pg-status", "질문을 입력하세요.", "error");
    el("pg-question").focus();
    return;
  }
  if (!indexVersion) {
    setStatus("pg-status", "실행할 인덱스 버전을 선택하세요.", "error");
    return;
  }

  let goldPages = null;
  if (el("pg-mode").value === "gold_context") {
    if (!state.goldPages.length) {
      setStatus("pg-status", "'지정한 쪽으로 답변'을 쓰려면 답변에 쓸 쪽을 하나 이상 추가하세요.", "error");
      el("pg-gold-page").focus();
      return;
    }
    goldPages = state.goldPages.map((g) => [g.doc, g.page]);
  }

  // 단계 편집기 설정 + 빠른 조정 (검색 방식·Top-K·재정렬·모델 필터는 서버가 마지막 검색 단계와 후처리에 적용)
  const cfg = structuredClone(state.pgConfig || state.defaultConfig || {});
  const topk = Number(el("pg-topk").value);
  const ctxTopk = Number(el("pg-ctx-topk").value);
  if (!Number.isInteger(topk) || topk < 1 || topk > 500 || !Number.isInteger(ctxTopk) || ctxTopk < 1 || ctxTopk > 50) {
    setStatus("pg-status", "Top-K 는 1~500, 문맥 Top-K 는 1~50 사이 정수로 입력하세요.", "error");
    return;
  }
  const method = el("pg-method").value;
  const quick = { top_k: topk, rerank: el("pg-rerank").checked, model_filter: el("pg-model-filter").checked,
    ...(method !== "custom" ? { method } : {}) };
  Object.assign(cfg, playgroundAnswerSetting(cfg));
  cfg.mode = el("pg-mode").value;
  cfg.cache = { ...(cfg.cache || {}), enabled: el("pg-cache").checked };

  if (compactLayout.matches) el("pg-settings-panel").open = false;
  el("pg-submit").disabled = true;
  setStatus("pg-status", "RAG 파이프라인을 실행하는 중입니다...", "loading");
  // 오래 걸리는 질의: 경과 시간과 취소 버튼
  const controller = new AbortController();
  state.queryAbort = controller;
  const started = Date.now();
  el("pg-elapsed").textContent = "0";
  el("pg-pending").hidden = false;
  const timer = setInterval(() => { el("pg-elapsed").textContent = String(Math.floor((Date.now() - started) / 1000)); }, 500);
  try {
    const payload = {
      question,
      index_version: indexVersion,
      config: cfg,
      quick,
      user: el("pg-user").value.trim() || "web",
      generate: el("pg-generate").checked,
    };
    if (goldPages) payload.gold_pages = goldPages;

    const result = await apiRequest("/query", { method: "POST", body: payload, sendOpenAI: true, signal: controller.signal });
    state.lastQueryResult = result;
    renderPlaygroundResult(result);
    const notes = result.config_notes?.length ? ` ${result.config_notes.join(" ")}` : "";
    setStatus("pg-status", result.error ? `실행 오류: ${result.error}` : `실행이 완료되었습니다 (${fmtMs(Date.now() - started)}).${notes}`, result.error ? "error" : "");
  } catch (err) {
    if (err.name === "AbortError") setStatus("pg-status", "화면에서 실행을 취소했습니다. 서버는 끝까지 처리할 수 있으며, 끝나면 Trace에 남습니다.");
    else setStatus("pg-status", err.message, "error");
  } finally {
    clearInterval(timer);
    el("pg-pending").hidden = true;
    state.queryAbort = null;
    el("pg-submit").disabled = false;
  }
}

function renderPlaygroundResult(res) {
  el("pg-result").hidden = false;
  el("pg-empty").hidden = true;
  closeModal("pg-citation-preview");
  el("pg-open-trace-btn").setAttribute("data-tip", `실행 ${res.run_id}\nTrace ${res.trace_id}`);

  const tags = el("pg-result-tags");
  tags.replaceChildren(
    h("span", { class: "tag", text: `총 ${fmtMs(res.total_ms)}` }),
    ...(cacheSummaryText(res.cache) ? [h("span", { class: `tag ${Object.values(res.cache || {}).some((c) => c.hit) ? "cache-tag" : ""}`, text: cacheSummaryText(res.cache) })] : []),
  );
  if (manyIndexes()) tags.append(h("span", { class: "tag", text: indexLabel(res.index_version), "data-tip": res.index_version }));
  if (res.generation) {
    tags.append(
      h("span", { class: "tag", text: llmLabel(res.generation) }),
      h("span", { class: "tag", text: `${res.generation.input_tokens ?? 0} → ${res.generation.output_tokens ?? 0} tok` }),
    );
  }

  el("pg-answer").textContent = res.error
    ? `오류: ${res.error}`
    : (res.final_answer || res.generation?.answer || "(답변 생성을 끈 실행입니다. 검색 결과만 있습니다.)");

  // 인용 검증
  const valBox = el("pg-validation-box");
  const citeChips = el("pg-citations-list");
  valBox.replaceChildren();
  citeChips.replaceChildren();
  if (res.validation) {
    const v = res.validation;
    const cls = v.status === "valid" ? "tag-ok" : (v.status === "no_citation" ? "tag-warn" : "tag-err");
    valBox.append(makeTag(statusLabel(v.status), cls));
    if (v.notes?.length) valBox.append(h("span", { text: v.notes.join(" · ") }));
    const ctxMap = new Map((res.context || []).map((c) => [c.chunk_id, c]));
    for (const c of v.citations || []) {
      const btn = h("button", {
        type: "button",
        class: `cite-chip ${c.exists_in_context ? "" : "invalid"}`,
        text: c.source_file ? `${c.source_file} p.${c.pdf_page ?? "?"}` : "출처 정보 없음",
        "data-tip": c.exists_in_context ? "검색해 넣은 문맥 안에 있는 인용" : "문맥에 없는 인용 — 지어낸 출처일 수 있습니다",
      });
      btn.addEventListener("click", () => openPlaygroundCitation(c, ctxMap.get(c.chunk_id)));
      citeChips.append(btn);
    }
  }

  // 검색 결과: 점수 막대
  const hits = res.retrieval || [];
  const maxScore = Math.max(0, ...hits.map((hh) => Number(hh.score) || 0));
  el("pg-ret-count").textContent = String(hits.length);
  el("pg-ret-list").replaceChildren(...hits.map((hh) => hitRow(hh, maxScore, mixedMethods(hits), res.index_version)));

  // 단계별 시간: 워터폴
  renderWaterfall(el("pg-timings"), timingsToStages(res.stage_timings_ms, res.cache));

  el("pg-ctx-count").textContent = String((res.context || []).length);
  el("pg-context-json").textContent = JSON.stringify(res.context || [], null, 2);
  el("pg-messages-json").textContent = JSON.stringify(res.messages || [], null, 2);
}

let pdfPreviewRequest = 0;

async function openPlaygroundCitation(citation, ctxRecord) {
  const request = ++pdfPreviewRequest;
  el("pg-cite-title").textContent = citation.pdf_page ? `PDF ${citation.pdf_page}쪽` : "인용 근거";
  openModal("pg-citation-preview", "pg-close-cite");
  el("pg-cite-open-pdf").hidden = !(citation.source_file && citation.pdf_page);
  el("pg-cite-open-pdf").dataset.doc = citation.source_file || "";
  el("pg-cite-open-pdf").dataset.page = citation.pdf_page || "";
  el("pg-cite-meta").textContent = citation.source_file || "";
  el("pg-cite-passage").hidden = !ctxRecord?.text;
  el("pg-cite-passage").textContent = ctxRecord?.text || "";
  el("pg-cite-img").removeAttribute("src");
  el("pg-cite-text").textContent = "";
  setStatus("pg-cite-status");

  if (!citation.source_file || !citation.pdf_page) {
    setStatus("pg-cite-status", "PDF 파일명 또는 페이지 정보가 없어 원본 페이지를 열 수 없습니다.", "error");
    return;
  }
  await whileLoading(el("pg-citation-preview").querySelector(".modal-body"), async () => {
    try {
      const data = await apiRequest(`/documents/${encodeURIComponent(citation.source_file)}/pages/${citation.pdf_page}?strip_breadcrumb=true&extract_tables=false`);
      if (request !== pdfPreviewRequest) return;
      const printed = data.page?.printed_page;
      el("pg-cite-meta").textContent = [citation.source_file, printed ? `인쇄 ${printed}쪽` : null].filter(Boolean).join(" · ");
      el("pg-cite-text").textContent = data.page?.text || data.page?.raw_text || "";
      await setImage(el("pg-cite-img"), data.image);
    } catch (err) {
      if (request === pdfPreviewRequest) setStatus("pg-cite-status", err.message, "error");
    }
  });
}

let vectorPreviewRequest = 0;

async function openVectorPreview(indexVersion, row, path) {
  const request = ++vectorPreviewRequest;
  const body = el("vector-preview-data");
  el("vector-preview-title").textContent = `벡터 ${row}행`;
  el("vector-preview-index").textContent = indexVersion;
  body.replaceChildren();
  setStatus("vector-preview-status", "벡터와 출처를 불러오는 중입니다.", "loading");
  openModal("vector-preview", "vector-preview-close");
  try {
    const [prov, item] = await Promise.all([
      apiRequest(`/indexes/${encodeURIComponent(indexVersion)}/vectors/${row}`),
      apiRequest(`/artifacts/item?${qs({ path, row: row + 1 })}`),
    ]);
    if (request !== vectorPreviewRequest) return;
    const source = prov.chunk;
    const page = source.pdf_pages?.[0];
    const values = Array.isArray(item.data) ? item.data : [];
    body.replaceChildren(
      h("div", { class: "block-head" },
        h("h3", { text: "색인에 사용한 청크" }),
        source.source_file && page ? pdfLink(source.source_file, page, source.text) : null),
      vectorSourceFacts(prov),
      h("pre", { class: "code-box", tabindex: 0, text: prov.search_text }),
      h("details", { class: "details-block", open: true },
        h("summary", { text: `벡터 값 · ${prov.dim}차원` }),
        h("pre", { class: "code-box vector-values", tabindex: 0, text: JSON.stringify(values, null, 2) })));
    setStatus("vector-preview-status");
  } catch (err) {
    if (request === vectorPreviewRequest) setStatus("vector-preview-status", err.message, "error");
  }
}

/** 인덱스 빌드 창: 파싱 → 청킹 계층 → 인덱스(색인 텍스트·임베딩) 단계 편집 + 캐시 정책 */
async function prepareBuildForm() {
  const [schema] = await Promise.all([ensureConfigSchema(), ensureOperators()]);
  if (!state.defaultConfig) state.defaultConfig = await apiRequest("/config/default");
  await ensureIndexes();
  if (!state.buildEditor) {
    state.buildEditor = buildPipelineEditor(el("build-pipeline"), { parts: OFFLINE_PARTS, scope: "offline", open: ["parse", "chunking", "indexes"] });
    state.buildEditor.onResolved(updateBuildMatch);
    state.buildForm = buildIndexCacheForm(el("build-config"), schema.$defs.CacheConfig.properties,
      () => updateBuildMatch(state.buildEditor.lastResult()));
    state.buildForm.set(state.defaultConfig.cache);
    state.buildEditor.set(state.defaultConfig);
    loadPresets(state.defaultConfig).then((list) => presetSelect(el("build-preset"), list, (p) => {
      const cur = state.buildEditor.get();
      state.buildEditor.set({ ...cur, parse: cur.parse, chunking: p.config.chunking, indexes: p.config.indexes });
      setStatus("pg-build-status", `'${p.label}' 구조를 적용했습니다. ${p.description}`);
    })).catch(() => {});
  } else {
    state.buildEditor.resolve();
  }
}

function updateBuildMatch(res) {
  if (!res) return;
  if (!res.ok) {
    el("build-match").textContent = "설정을 고치면 같은 설정의 인덱스가 있는지 알려 드립니다.";
    return;
  }
  const cache = state.buildForm?.get();
  const rebuild = res.index_status === "ready" && (cache?.enabled === false || ["write", "bypass"].includes(cache?.index));
  const label = res.index_version ? indexLabel(res.index_version) : "";
  el("build-match").textContent = res.index_status === "ready"
    ? (rebuild ? `같은 설정의 인덱스(${label})가 있지만, 캐시 정책에 따라 다시 빌드합니다.`
      : `같은 설정의 인덱스가 이미 있습니다 (${label}). 빌드하면 새로 만들지 않고 그대로 씁니다.`)
    : res.index_status === "building" ? "같은 설정의 인덱스를 지금 빌드하는 중입니다."
      : `이 설정의 인덱스는 아직 없습니다. 새로 빌드합니다${res.legacy ? "" : " (계층·인덱스 구성이 예전 형식과 달라 새 형식으로 저장)"}.`;
}

async function submitIndexBuild(event) {
  event.preventDefault();
  const res = state.buildEditor ? await state.buildEditor.resolve() : null;
  if (!res || !res.ok) {
    setStatus("pg-build-status", res ? `설정을 확인하세요 · ${res.errors.join(" · ")}` : "설정 편집기를 불러오지 못했습니다.", "error");
    return;
  }
  const cfg = structuredClone(res.config);  // 검색 단계는 서버가 이 인덱스 구조에 맞춘 기본값 (빌드에는 쓰이지 않음)
  cfg.cache = { ...cfg.cache, ...state.buildForm.get() };
  setStatus("pg-build-status", "인덱스 빌드 작업을 대기열에 등록하는 중입니다...", "loading");
  try {
    const res = await apiRequest("/indexes", {
      method: "POST",
      body: { config: cfg, user: el("pg-b-user").value.trim() || "web" },
    });
    closeModal("pg-build-panel");
    setStatus("pg-status", "인덱스 빌드를 대기열에 추가했습니다. 끝나면 알림이 뜨고 인덱스 목록이 저절로 갱신됩니다.");
    el("pg-status").setAttribute("data-tip", res.job_id || "");
    watchJob(res.job_id);
  } catch (err) {
    setStatus("pg-build-status", err.message, "error");
  }
}

export { addGoldPage, applyPlaygroundPipeline, bindPlaygroundConfig, initPlayground, invalidateOpenAIModels, loadOpenAIModels, modelCatalog, modelCatalogMessage, openPlaygroundCitation, openPlaygroundPipeline, openVectorPreview, playgroundAnswerSetting, populateIndexSelect, prepareBuildForm, runPlaygroundQuery, submitIndexBuild, syncPlaygroundModels, updateIndexNote, updateOpenAINotes };

export function handlePgRefreshMetaClick() {
  return whileLoading(viewEl("playground"), () => initPlayground(true));
}

export function handlePgIndexChange() { updateIndexNote(); bindPlaygroundConfig(state.pgConfig || state.defaultConfig); }

export function handlePgGoldPageKeydown(e) { if (e.key === "Enter") { e.preventDefault(); addGoldPage(); } }

export function handlePgAdvResetClick() {
  state.pgEditor?.set(state.defaultConfig);
  setStatus("pg-pipeline-status", "기본 설정으로 되돌렸습니다. '적용'을 눌러야 반영됩니다.");
}

export function handlePgModelFocus() { if (el("pg-provider").value === "openai") loadOpenAIModels(); }

export function handlePgCancelClick() {
  return state.queryAbort?.abort();
}

export function handlePgModeChange() {
  el("pg-gold-wrap").hidden = el("pg-mode").value !== "gold_context";
}

export function handlePgGenerateChange() {
  syncGenerateFields();
}

export function handlePgFormSubmit(e) {
  return whileLoading(document.querySelector(".pg-main"), () => runPlaygroundQuery(e));
}

export function handlePgCloseBuildClick() {
  return closeModal("pg-build-panel");
}

export function handlePgCloseCiteClick() {
  return closeModal("pg-citation-preview");
}

export function handlePgOpenTraceBtnClick() {
  if (state.lastQueryResult?.trace_id) navigate("traces", { trace: state.lastQueryResult.trace_id });
}

export function handlePgCiteOpenPdfClick() {
  const btn = el("pg-cite-open-pdf");
  closeModal("pg-citation-preview");
  navigate("pdf", { doc: btn.dataset.doc, page: btn.dataset.page });
}

export function openBuildDialog() {
  setStatus("pg-build-status");
  openModal("pg-build-panel");
  prepareBuildForm().catch((error) => setStatus("pg-build-status", error.message, "error"));
}
