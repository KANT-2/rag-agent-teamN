import { JOB_KIND_LABELS, apiRequest, columnChart, confirmDialog, el, fmtMs, fmtRatio, fmtShort, fmtTime, h, indexLabel, makeRow, manyIndexes, navigate, pairBar, parseHash, qs, setStatus, sizeLabel, state, statusLabel, viewEl, whileLoading } from "./browser.js";
import { initPlayground, openPlaygroundCitation, openVectorPreview } from "./playground.js";
import { jobProgress, jobRow, refreshExperiments } from "./experiments.js";
import { openArtifactPreview } from "./artifacts.js";

/* ============================================================================
 * 1. HOME (GET /api/overview, /api/indexes, /api/runs)
 * ========================================================================== */
function updateHomeNodeState(nodeId, stages) {
  const states = stages.map((stage) => stage.status);
  const mode = states.includes("error") ? "state-error"
    : states.includes("running") ? "state-running"
    : states.includes("ok") ? "state-ok"
    : "";
  el(nodeId).className = `pipe-node ${mode}`.trim();
}

const JOB_COLORS = { done: "var(--good)", running: "var(--s1)", queued: "var(--idle)", failed: "var(--crit)" };
const JOB_LABELS = { done: "완료", running: "실행 중", queued: "대기", failed: "실패" };

async function refreshHome() {
  const requestId = ++state.homeRequest;
  setStatus("home-status", "불러오는 중", "loading");
  try {
    const [overview, indexes, runs, exps] = await Promise.all([
      apiRequest("/overview"),
      apiRequest("/indexes").catch(() => []),
      apiRequest("/runs?limit=24&source=manual").catch(() => []),
      apiRequest("/experiments?compact=true").catch(() => []),
    ]);
    if (requestId !== state.homeRequest) return;
    state.indexes = indexes;
    state.runs = runs;

    el("kpi-documents").textContent = String(overview.documents ?? 0);
    el("kpi-indexes").textContent = String(overview.indexes ?? 0);
    el("kpi-experiments").textContent = String(overview.experiments ?? 0);
    el("kpi-runs").textContent = String(overview.runs ?? 0);

    // 파이프라인
    el("home-node-pdf-meta").textContent = `${overview.documents ?? 0}개 문서`;
    updateHomeNodeState("home-node-pdf", [{ status: overview.documents ? "ok" : "" }]);
    const latestRun = runs[0];
    const index = latestRun?.index_version
      ? indexes.find((item) => item.index_version === latestRun.index_version)
      : (indexes.find((item) => item.status === "ready") || indexes[0]);
    el("home-node-index-meta").textContent = index
      ? `${indexLabel(index.index_version)} · ${(index.chunk_count ?? 0).toLocaleString("ko")}청크`
      : "인덱스 없음";
    el("home-node-index-meta").setAttribute("data-tip", index?.index_version || "");
    updateHomeNodeState("home-node-index", [{ status: { ready: "ok", building: "running", failed: "error" }[index?.status] }]);
    for (const node of ["retrieval", "generation", "validation"]) updateHomeNodeState(`home-node-${node}`, []);

    if (latestRun) {
      el("home-latest-run-label").textContent = `최근 실행 기준 · ${fmtTime(latestRun.created_at)}`;
      el("home-latest-run-label").setAttribute("data-tip", latestRun.question || "");
      el("home-node-retrieval-meta").textContent = `${latestRun.summary?.n_results ?? "-"}건 검색`;
      const stages = latestRun.trace_id
        ? await apiRequest(`/traces/${encodeURIComponent(latestRun.trace_id)}`).catch(() => [])
        : [];
      if (requestId !== state.homeRequest) return;
      const retrievalStages = ["query_processing", "query_embedding", "dense_retrieval", "bm25_retrieval", "rrf_fusion", "reranking"];
      const generation = stages.find((stage) => stage.stage_name === "llm_generation");
      const validation = stages.find((stage) => stage.stage_name === "citation_validation");
      const toks = latestRun.summary?.tokens;
      el("home-node-generation-meta").textContent = generation
        ? `${fmtShort(generation.duration_ms)}${toks && toks[0] != null ? ` · ${toks[0]}→${toks[1]} tok` : ""}`
        : "생성 안 함";
      el("home-node-validation-meta").textContent = statusLabel(latestRun.summary?.validation || validation?.status || "-");
      updateHomeNodeState("home-node-retrieval", stages.filter((stage) => retrievalStages.includes(stage.stage_name)));
      updateHomeNodeState("home-node-generation", generation ? [generation] : []);
      updateHomeNodeState("home-node-validation", validation ? [validation] : []);
      el("home-node-validation").href = `#traces?trace=${encodeURIComponent(latestRun.trace_id || "")}`;
    } else {
      el("home-latest-run-label").textContent = "실행 기록 없음";
      el("home-node-retrieval-meta").textContent = "질의 실행에서 시작";
      el("home-node-generation-meta").textContent = "-";
      el("home-node-validation-meta").textContent = "-";
    }

    // 최근 실행: 소요 시간 막대 (왼쪽이 오래된 실행)
    el("home-runs-empty").hidden = runs.length > 0;
    el("home-runs-chart").hidden = runs.length === 0;
    el("home-runs-caption").hidden = runs.length === 0;
    if (runs.length) {
      columnChart(el("home-runs-chart"), [...runs].reverse().map((run) => ({
        value: run.total_ms,
        err: run.status === "error",
        tip: `${run.question || "질문 없음"}\n${fmtTime(run.created_at)} · ${statusLabel(run.status)} · ${fmtMs(run.total_ms)}${run.summary?.validation ? ` · ${statusLabel(run.summary.validation)}` : ""}`,
        onClick: () => navigate("traces", { trace: run.trace_id || "" }),
      })), { label: "최근 실행별 총 소요 시간" });
    }
    el("home-runs-list").replaceChildren(...runs.slice(0, 5).map((run) => makeRow({
      title: run.question || "질문 없음",
      href: `#traces?trace=${encodeURIComponent(run.trace_id || "")}`,
      aside: h("span", { class: `tag ${run.status === "error" ? "tag-err" : ""}`, text: fmtShort(run.total_ms) }),
      meta: [fmtTime(run.created_at), manyIndexes() ? indexLabel(run.index_version) : null,
        run.summary?.validation ? statusLabel(run.summary.validation) : null].filter(Boolean).join(" · "),
    })));

    // 실험별 성능: 데이터셋을 하나 골라 그 안에서 Hit@5 상위 8개
    state.homeExperiments = exps;
    const datasets = [...new Set(exps.filter((e) => e.summary?.["hit@5"] != null).map((e) => e.dataset_name))];
    const dsSel = el("home-exp-dataset");
    const keepDs = dsSel.value;
    dsSel.replaceChildren(...datasets.map((d) => h("option", { value: d, text: d })));
    dsSel.closest("label").hidden = datasets.length < 2;
    if (datasets.includes(keepDs)) dsSel.value = keepDs;
    else if (datasets.length) dsSel.value = exps.find((e) => e.summary?.["hit@5"] != null).dataset_name;
    renderHomeExperimentChart();
    await loadCacheBlock();

    // 작업 큐: 큐 전체의 상태 분포 + 최근 작업
    const jobs = overview.jobs || [];
    const counts = overview.job_counts || jobs.reduce((acc, j) => ({ ...acc, [j.status]: (acc[j.status] || 0) + 1 }), {});
    const totalJobs = Object.values(counts).reduce((sum, n) => sum + n, 0);
    el("home-jobs-empty").hidden = totalJobs > 0;
    el("home-jobs-count").textContent = totalJobs ? `전체 ${totalJobs.toLocaleString("ko")}건` : "";
    const order = ["running", "queued", "failed", "done"].filter((k) => counts[k]);
    el("home-jobs-summary").replaceChildren(...(totalJobs ? [
      h("div", { class: "stack-bar", role: "img", "aria-label": order.map((k) => `${JOB_LABELS[k] || k} ${counts[k]}`).join(", ") },
        ...order.map((k) => h("span", { style: `flex:${counts[k]};background:${JOB_COLORS[k] || "var(--idle)"}`, "data-tip": `${JOB_LABELS[k] || k} ${counts[k]}건` }))),
      h("div", { class: "legend" }, ...order.map((k) => h("span", {},
        h("i", { style: `background:${JOB_COLORS[k] || "var(--idle)"}` }), `${JOB_LABELS[k] || k} ${counts[k].toLocaleString("ko")}`))),
    ] : []));
    // 실행 중·대기 중인 작업을 먼저 보여 준다
    const active = jobs.filter((j) => j.status === "running" || j.status === "queued");
    const rest = jobs.filter((j) => j.status !== "running" && j.status !== "queued");
    el("home-jobs-list").replaceChildren(...[...active, ...rest].slice(0, 4).map((job) => jobRow(job)));

    setStatus("home-status");
  } catch (err) {
    if (requestId === state.homeRequest) setStatus("home-status", err.message, "error");
  }
}

async function loadCacheBlock() {
  try {
    renderCacheBlock(await apiRequest("/cache"));
  } catch (err) {
    el("cache-total").textContent = `캐시 정보를 불러오지 못했습니다: ${err.message}`;
  }
}

function renderCacheBlock(data) {
  const t = data.total;
  el("cache-total").textContent = t.entries
    ? `${t.entries.toLocaleString("ko")}개 · ${sizeLabel(t.bytes)} · 적중 ${t.hits.toLocaleString("ko")}회 · 약 ${fmtShort(t.saved_ms)} 절약${t.saved_cost ? ` · $${t.saved_cost.toFixed(4)} 절약` : ""}`
    : "쌓인 캐시가 없습니다.";
  el("cache-clear-all").hidden = !t.entries;
  el("cache-list").replaceChildren(...data.stages.filter((st) => st.stage !== "index" && st.entries).map((st) => {
    const label = CACHE_STAGE_LABELS[st.stage] || st.stage;
    const clear = h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "비우기", "aria-label": `${label} 캐시 비우기` });
    clear.addEventListener("click", () => clearCache(st.stage, label, st.entries));
    return makeRow({
      title: label,
      tip: st.stage,
      aside: clear,
      meta: `${st.entries.toLocaleString("ko")}개 · ${sizeLabel(st.bytes)} · 적중 ${st.hits.toLocaleString("ko")}회 · 약 ${fmtShort(st.saved_ms)} 절약${st.saved_cost ? ` · $${st.saved_cost.toFixed(4)}` : ""}`,
    });
  }));
}

async function clearCache(stage, label, entries) {
  const what = stage ? `'${label}' 캐시 ${entries.toLocaleString("ko")}개` : "모든 캐시";
  const ok = await confirmDialog("캐시 비우기", `${what}를 비울까요? 인덱스·실행 기록·산출물은 지우지 않습니다. 다음 실행은 해당 단계를 다시 계산합니다.`, "비우기");
  if (!ok) return;
  try {
    const res = await apiRequest(`/cache${stage ? `?${qs({ stage })}` : ""}`, { method: "DELETE" });
    showToast(`${stage ? label : "전체"} 캐시 ${res.deleted.toLocaleString("ko")}개를 비웠습니다.`);
    await loadCacheBlock();
  } catch (err) {
    showToast(`캐시를 비우지 못했습니다: ${err.message}`, true);
  }
}

function renderHomeExperimentChart() {
  const ds = el("home-exp-dataset").value;
  const pool = (state.homeExperiments || []).filter((e) => e.summary?.["hit@5"] != null && (!ds || e.dataset_name === ds));
  const top = [...pool].sort((a, b) => b.summary["hit@5"] - a.summary["hit@5"] || (b.summary["mrr@10"] ?? 0) - (a.summary["mrr@10"] ?? 0)).slice(0, 8);
  const nameCount = top.reduce((acc, e) => ({ ...acc, [e.name]: (acc[e.name] || 0) + 1 }), {});
  el("home-exp-legend").hidden = top.length === 0;
  el("home-exp-chart").replaceChildren(...(top.length
    ? top.map((e) => pairBar({
      label: nameCount[e.name] > 1 ? `${e.name} · ${fmtTime(e.created_at)}` : e.name,
      a: e.summary["hit@5"],
      b: e.summary["mrr@10"],
      max: 1,
      wide: true,
      tip: `${e.name} · ${fmtTime(e.created_at)} (${e.dataset_name})\nHit@5 ${fmtRatio(e.summary["hit@5"])} · MRR@10 ${fmtRatio(e.summary["mrr@10"])}`,
      onClick: () => navigate("experiments", { exp: e.experiment_id }),
    }))
    : [h("div", { class: "chart-empty", text: "완료된 실험이 없습니다." })]));
}

/* ---------------- 인덱스 빌드의 캐시 설정 ---------------- */
const CACHE_MODE_LABELS = { read_write: "읽고 쓰기", read: "읽기만", write: "새로 계산해 덮어쓰기", bypass: "사용 안 함" };
const CACHE_STAGE_LABELS = {
  pdf_parsing: "PDF 파싱", embedding: "청크 임베딩", index: "인덱스 재사용", query_embedding: "질문 임베딩",
  retrieval: "검색 (검색기·융합)", reranking: "재정렬", llm_generation: "LLM 생성", summary: "LLM 요약 (인덱스)",
};
/** Trace 단계 중 캐시 대상인 것 (값이 비어 있으면 '캐시 안 씀') */
const CACHEABLE_STAGES = new Set(["pdf_parsing", "embedding", "query_embedding", "dense_retrieval", "bm25_retrieval",
  "rrf_fusion", "weighted_fusion", "reranking", "llm_generation"]);
const BUILD_CACHE_FIELDS = {
  enabled: { label: "캐시 사용", help: "끄면 모든 단계를 다시 계산합니다. 설정 해시는 바뀌지 않습니다." },
  pdf_parsing: { label: "PDF 파싱", help: "PDF 내용과 파싱 설정이 같으면 재사용합니다." },
  embedding: { label: "청크 임베딩", help: "텍스트와 임베딩 설정이 같은 벡터를 재사용합니다." },
  index: { label: "인덱스 재사용", help: "새로 계산하거나 캐시를 끄면 같은 인덱스를 다시 빌드합니다." },
  summary: { label: CACHE_STAGE_LABELS.summary },
};
let configSchema = null;

async function ensureConfigSchema() {
  if (!configSchema) configSchema = await apiRequest("/config/schema");
  return configSchema;
}

/** 구분자 같은 문자열 목록: 한 줄에 하나, 따옴표로 감싼 JSON 문자열 */
function parseStringLines(text, label) {
  const out = [];
  for (const [i, line] of text.split("\n").entries()) {
    if (!line.trim()) continue;
    try {
      const v = JSON.parse(line.trim());
      if (typeof v !== "string") throw new Error();
      out.push(v);
    } catch {
      throw new Error(`${label} ${i + 1}번째 줄: 따옴표로 감싼 문자열로 적으세요 (예: "\\n").`);
    }
  }
  return out;
}

function buildIndexCacheForm(container, properties, onChange) {
  const inputs = new Map();
  const fields = Object.entries(BUILD_CACHE_FIELDS).map(([key, { label, help }]) => {
    const id = `bld-cache-${key}`;
    const checkbox = properties[key].type === "boolean";
    const input = checkbox
      ? h("input", { id, type: "checkbox" })
      : h("select", { id }, ...properties[key].enum.map((value) =>
          h("option", { value, text: CACHE_MODE_LABELS[value] || value })));
    input.addEventListener("change", onChange);
    inputs.set(key, input);
    const fieldLabel = checkbox
      ? h("label", { class: "checkbox-label", for: id }, input, label)
      : h("label", { class: "cfg-label", for: id, text: label });
    return h("div", { class: checkbox ? "cfg-field cfg-bool" : "cfg-field" },
      fieldLabel, checkbox ? null : input,
      h("code", { class: "cfg-key", text: `cache.${key}` }),
      help ? h("span", { class: "field-note", text: help }) : null);
  });
  container.replaceChildren(h("fieldset", { class: "cfg-section" },
    h("legend", { text: "캐시" }), h("div", { class: "cfg-grid" }, ...fields)));

  return {
    set(cache) {
      for (const [key, input] of inputs) {
        if (input.type === "checkbox") input.checked = cache[key];
        else input.value = cache[key];
      }
    },
    get() {
      return Object.fromEntries(Array.from(inputs, ([key, input]) =>
        [key, input.type === "checkbox" ? input.checked : input.value]));
    },
  };
}

/* ---------------- 캐시 표시 ---------------- */
/** 실행 결과의 cache({단계: {hit, saved_ms}})를 한 줄로 */
function cacheSummaryText(cacheMap) {
  const entries = Object.values(cacheMap || {});
  if (!entries.length) return null;
  const used = entries.filter((c) => c.hit !== null && c.hit !== undefined);
  if (!used.length) return "캐시 안 씀";
  const hits = used.filter((c) => c.hit);
  const saved = hits.reduce((sum, c) => sum + (c.saved_ms || 0), 0);
  return hits.length ? `캐시 적중 ${hits.length}/${used.length}단계 · 약 ${fmtShort(saved)} 절약` : `캐시 미적중 (${used.length}단계 저장)`;
}

/* ---------------- 출처 표시 ---------------- */
const BASIS_LABELS = { explicit: "본문에 모델 명시", document_default: "문서 기본 모델", unknown: "근거 없음" };

function previewLink(href, label, open) {
  return h("a", { href, class: "prov-link", text: label, "aria-haspopup": "dialog", onclick: (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    open();
  } });
}

function pdfLink(file, page, text = "") {
  return previewLink(`#pdf?${qs({ doc: file, page })}`, `PDF ${page}쪽 보기`,
    () => openPlaygroundCitation({ source_file: file, pdf_page: page }, { text }));
}

function vectorLink(indexVersion, row) {
  const path = `indexes/${indexVersion}/vectors.npy`;
  return previewLink(`#artifacts?${qs({ path, row: row + 1 })}`, `벡터 ${row}행 보기`,
    () => openVectorPreview(indexVersion, row, path));
}

function artifactLink(path, label, row = 1, options = {}) {
  return previewLink(`#artifacts?${qs({ path, row: row > 1 ? row : null })}`, label,
    () => openArtifactPreview(path, row, options));
}

/** 검색 결과 한 건의 출처 줄: 벡터 행 · 문자 위치 · 적용 모델(근거) · PDF/벡터 바로가기 */
function provenanceLine(hit, indexVersion) {
  const page = hit.pdf_page ?? hit.pdf_pages?.[0];
  const models = (hit.applicable_models || hit.models || []).join(", ");
  const bits = [
    hit.vector_row != null ? `벡터 #${hit.vector_row}` : null,
    hit.char_start != null ? `문자 ${hit.char_start.toLocaleString("ko")}–${hit.char_end.toLocaleString("ko")}` : null,
    models ? `모델 ${models}` : null,
    hit.model_scope_basis ? `근거: ${BASIS_LABELS[hit.model_scope_basis] || hit.model_scope_basis}` : null,
  ].filter(Boolean);
  return h("div", { class: "prov-line" },
    h("span", { class: "prov-bits", text: bits.join(" · "), "data-tip": hit.section_path?.length ? hit.section_path.join(" > ") : null }),
    h("span", { class: "prov-links" },
      hit.source_file && page ? pdfLink(hit.source_file, page, hit.text) : null,
      indexVersion && hit.vector_row != null ? vectorLink(indexVersion, hit.vector_row) : null));
}

/* ---------------- 작업 큐 감시 ---------------- */
const jobWatch = { timer: 0, known: new Map(), running: false };

function scheduleJobPoll(ms) {
  clearTimeout(jobWatch.timer);
  if (ms) jobWatch.timer = setTimeout(pollJobs, ms);
}

/** 방금 넣은 작업을 기억해 두고 바로 확인을 시작한다 */
function watchJob(jobId) {
  if (jobId) jobWatch.known.set(jobId, "queued");
  pollJobs();
}

async function pollJobs() {
  if (jobWatch.running) return;
  jobWatch.running = true;
  try {
    const jobs = await apiRequest("/jobs?limit=30");
    const active = jobs.filter((j) => j.status === "queued" || j.status === "running");
    for (const j of jobs) {
      const prev = jobWatch.known.get(j.job_id);
      if ((prev === "queued" || prev === "running") && (j.status === "done" || j.status === "failed")) onJobFinished(j);
      jobWatch.known.set(j.job_id, j.status);
    }
    renderJobBadge(active);
    scheduleJobPoll(active.length ? 5000 : 0);
  } catch {
    scheduleJobPoll(jobWatch.known.size ? 15000 : 0);
  } finally {
    jobWatch.running = false;
  }
}

function renderJobBadge(active) {
  const badge = el("job-badge");
  badge.hidden = active.length === 0;
  if (!active.length) return;
  const running = active.find((j) => j.status === "running");
  const prog = running ? jobProgress(running.progress) : null;
  el("job-badge-text").textContent = `작업 ${active.length}건 진행 중${prog ? ` · ${prog.done}/${prog.total}` : ""}`;
  badge.setAttribute("data-tip", active.map((j) => `${JOB_KIND_LABELS[j.kind] || j.kind} · ${statusLabel(j.status)}${j.progress ? ` · ${j.progress}` : ""}`).join("\n"));
}

function onJobFinished(job) {
  const name = JOB_KIND_LABELS[job.kind] || job.kind;
  const subject = `${name}${hasFinalConsonant(name) ? "이" : "가"}`;
  showToast(job.status === "done" ? `${subject} 끝났습니다.` : `${subject} 실패했습니다${job.error ? `: ${String(job.error).slice(0, 80)}` : "."}`, job.status !== "done");
  // 결과가 바뀌었을 수 있는 데이터를 다시 받는다(화면은 깜빡이지 않게 조용히)
  state.indexes = [];
  const { view } = parseHash();
  if (view === "home") refreshHome();
  else if (view === "playground") initPlayground(true);
  else if (view === "experiments") refreshExperiments();
}

/** 한글 마지막 글자에 받침이 있는지(조사 이/가 고르기) */
function hasFinalConsonant(word) {
  const code = String(word).trim().slice(-1).charCodeAt(0) - 0xac00;
  return code >= 0 && code <= 11171 && code % 28 !== 0;
}

function showToast(text, isError = false) {
  const toast = el("toast");
  el("toast-text").textContent = text;
  toast.classList.toggle("error", isError);
  toast.hidden = false;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => { toast.hidden = true; }, 8000);
}

/* ---------------- 입력값 기억(이 브라우저에서만) ---------------- */
const PREF_KEY = "rag-lab-prefs";
const PREF_FIELDS = ["pg-index", "pg-method", "pg-topk", "pg-ctx-topk", "pg-model-filter", "pg-rerank", "pg-cache", "pg-generate",
  "pg-mode", "pg-provider", "pg-model", "pg-user", "ret-method", "ret-topk", "ret-model-filter", "ret-rerank", "pg-b-user"];

function readPrefs() {
  try { return JSON.parse(localStorage.getItem(PREF_KEY) || "{}"); } catch { return {}; }
}

function savePref(id) {
  const node = el(id);
  const prefs = readPrefs();
  prefs[id] = node.type === "checkbox" ? node.checked : node.value;
  try { localStorage.setItem(PREF_KEY, JSON.stringify(prefs)); } catch { /* 저장소를 못 쓰면 기억하지 않는다 */ }
}

function restorePrefs(ids) {
  const prefs = readPrefs();
  for (const id of ids) {
    if (!(id in prefs)) continue;
    const node = el(id);
    if (node.type === "checkbox") node.checked = Boolean(prefs[id]);
    else if (node.tagName === "SELECT") { if ([...node.options].some((o) => o.value === prefs[id])) node.value = prefs[id]; }
    else node.value = prefs[id];
  }
}

export { BASIS_LABELS, CACHEABLE_STAGES, PREF_FIELDS, artifactLink, buildIndexCacheForm, cacheSummaryText, clearCache, ensureConfigSchema, parseStringLines, pdfLink, pollJobs, provenanceLine, refreshHome, renderHomeExperimentChart, restorePrefs, savePref, showToast, vectorLink, watchJob };

export function handleHomeRefreshClick() {
  return whileLoading(viewEl("home"), refreshHome);
}

export function handleCacheClearAllClick() {
  return clearCache(null, "전체", 0);
}

export function saveFormPreference(event) {
  if (PREF_FIELDS.includes(event.target.id)) savePref(event.target.id);
}
