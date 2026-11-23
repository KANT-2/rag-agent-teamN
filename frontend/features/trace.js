import { CACHEABLE_STAGES, cacheSummaryText, pdfLink, provenanceLine } from "./overview.js";
import { TRACE_TYPE_LABELS, apiRequest, el, ensureIndexes, fmtMs, fmtShort, fmtTime, h, hbar, indexLabel, llmLabel, makeRow, makeTag, manyIndexes, markListSelected, mountChart, parseHash, postLabel, qs, renderSelectableList, renderWaterfall, retrievalLabel, revealCompactDetail, setRouteParams, setStatus, stageKind, stageLabel, state, statusCls, statusLabel, sv, timingsToStages, viewEl, whileLoading, withBusyButton } from "./browser.js";
import { openArtifactPreview } from "./artifacts.js";

/* ============================================================================
 * 4. TRACE & RUN COMPARISON (GET /api/traces, /api/runs, /api/runs/{id})
 * ========================================================================== */
function switchTraceTab(tab) {
  for (const btn of document.querySelectorAll("[data-trace-tab]")) {
    const selected = btn.dataset.traceTab === tab;
    btn.setAttribute("aria-selected", String(selected));
    btn.tabIndex = selected ? 0 : -1;
  }
  el("trace-tab-stages").hidden = tab !== "stages";
  el("trace-tab-compare").hidden = tab !== "compare";
  setRouteParams({ tab: tab === "compare" ? "compare" : null });
}

export function handleTraceTabsKeyDown(event) {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  const tabs = Array.from(event.currentTarget.querySelectorAll("[data-trace-tab]"));
  const current = tabs.indexOf(event.target);
  if (current < 0) return;
  event.preventDefault();
  const next = event.key === "Home" ? tabs[0] : event.key === "End" ? tabs.at(-1)
    : tabs[(current + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
  switchTraceTab(next.dataset.traceTab);
  next.focus();
}

const TRACE_PAGE_SIZE = 50;

function traceFilterParams() {
  return {
    search: el("trace-search").value.trim(),
    source: el("trace-source").value,
    errors_only: el("trace-errors").checked ? "true" : undefined,
  };
}

/** Trace 화면 진입: 주소의 필터·선택을 복원하고 목록·상세·비교 후보를 함께 불러온다 */
async function refreshTraces(deepTraceId = null) {
  const { params } = parseHash();
  if (params.has("q")) el("trace-search").value = params.get("q");
  if (params.has("source")) el("trace-source").value = params.get("source");
  el("trace-errors").checked = params.get("err") === "1";
  const tab = params.get("tab") === "compare" ? "compare" : "stages";
  try {
    await Promise.all([
      loadTraceList(false, deepTraceId),
      loadCompareRuns(),
      ensureIndexes(),
    ]);
    switchTraceTab(tab);
    if (tab === "compare" && params.get("a") && params.get("b")) {
      ensureCompareRun("a", params.get("a"));
      ensureCompareRun("b", params.get("b"));
      await loadRunComparison();
    }
    if (deepTraceId && tab === "stages") revealCompactDetail("trace-detail-title");
  } catch (err) {
    setStatus("trace-list-status", err.message, "error");
  }
}

async function loadTraceList(append = false, deepTraceId = null) {
  const offset = append ? state.traces.length : 0;
  const f = traceFilterParams();
  const req = (state.traceListReq = (state.traceListReq || 0) + 1);
  const { data, total } = await apiRequest(`/traces?${qs({ ...f, limit: TRACE_PAGE_SIZE, offset })}`, { withTotal: true });
  if (req !== state.traceListReq) return; // 더 최근 요청이 있으면 이 응답은 버린다
  state.traces = append ? [...state.traces, ...data] : data;
  state.tracesTotal = total;
  setRouteParams({ q: f.search, source: f.source === "manual" ? null : f.source, err: f.errors_only ? "1" : null });
  renderTraceList();
  setStatus("trace-list-status", state.traces.length ? "" : "조건에 맞는 Trace가 없습니다.");
  if (!append) {
    const target = deepTraceId || parseHash().params.get("trace")
      || (state.traces.some((t) => t.trace_id === state.selectedTraceId) ? state.selectedTraceId : state.traces[0]?.trace_id);
    if (target) await openTraceDetail(target);
    else el("trace-detail").hidden = true;
  }
}

function renderTraceList() {
  const items = state.traces.map((t) => {
    const failed = Boolean(t.has_error) || t.run_status === "error";
    return {
      key: t.trace_id,
      label: traceTitle(t),
      error: failed,
      meta: [failed ? "오류" : null, fmtTime(t.started_at), TRACE_TYPE_LABELS[t.stage_type] || t.stage_type,
        t.experiment_id ? "실험" : null, t.total_ms != null ? fmtShort(t.total_ms) : `${t.stages}단계`].filter(Boolean).join(" · "),
    };
  });
  renderSelectableList("trace-list", items, state.selectedTraceId, async (id) => {
    await openTraceDetail(id);
    revealCompactDetail("trace-detail-title");
  });
  el("trace-list-count").textContent = state.tracesTotal ? `${state.tracesTotal.toLocaleString("ko")}건 중 ${state.traces.length.toLocaleString("ko")}건` : "";
  el("trace-more").hidden = state.traces.length >= (state.tracesTotal || 0);
}

/** Trace 이름: 질의면 질문, 인덱스 빌드면 인덱스 설명 */
function traceTitle(t) {
  if (t.question) return t.question;
  const run = state.runs.find((r) => r.trace_id === t.trace_id || (t.run_id && r.run_id === t.run_id));
  if (run?.question) return run.question;
  const idx = state.indexes.find((i) => i.trace_id === t.trace_id);
  if (idx) return `인덱스 빌드 · ${indexLabel(idx.index_version)}`;
  return t.stage_type === "offline" ? "인덱스 빌드" : `질의 (${fmtTime(t.started_at)})`;
}

// 실행 비교 콤보박스: 서버에서 질문으로 20건씩 찾는다.
const compareRunCache = new Map();

function compareOptionLabel(r) {
  return `${fmtTime(r.created_at)} · ${(r.question || "질문 없음").slice(0, 60)}${r.status === "ok" ? "" : ` [${statusLabel(r.status)}]`}`;
}

function setCompareRun(slot, run, fallbackId = "") {
  const input = el(`cmp-${slot}-input`);
  const id = run?.run_id || fallbackId;
  el(`cmp-run-${slot}`).value = id;
  input.value = run ? compareOptionLabel(run) : (id ? `주소로 연 실행 (${id})` : "");
  input.dataset.selectedLabel = input.value;
  input.title = id;
  if (run) compareRunCache.set(run.run_id, run);
}

/** 아직 고르지 않았으면 가장 최근 실행 두 건을 기본으로 둔다 */
async function loadCompareRuns() {
  if (el("cmp-run-a").value && el("cmp-run-b").value) return;
  const req = (state.cmpRunsReq = (state.cmpRunsReq || 0) + 1);
  const data = await apiRequest(`/runs?${qs({ limit: 2, source: el("cmp-source").value })}`);
  if (req !== state.cmpRunsReq) return;
  if (!el("cmp-run-a").value && data[0]) setCompareRun("a", data[0]);
  if (!el("cmp-run-b").value && data[1]) setCompareRun("b", data[1]);
}

/** 주소로 받은 실행 */
function ensureCompareRun(slot, runId) {
  setCompareRun(slot, compareRunCache.get(runId), runId);
}

function swapCompareRuns() {
  const a = { id: el("cmp-run-a").value, run: compareRunCache.get(el("cmp-run-a").value) };
  const b = { id: el("cmp-run-b").value, run: compareRunCache.get(el("cmp-run-b").value) };
  setCompareRun("a", b.run, b.id);
  setCompareRun("b", a.run, a.id);
}

function setupRunCombobox(slot) {
  const input = el(`cmp-${slot}-input`);
  const list = el(`cmp-${slot}-list`);
  const st = { items: [], total: 0, active: -1, req: 0, timer: 0 };
  const optId = (i) => (i === st.items.length ? `cmp-${slot}-more` : `cmp-${slot}-opt-${i}`);
  const hasMore = () => st.items.length < st.total;
  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    st.active = -1;
  };
  // 고른 실행의 이름이 그대로면 검색어가 없는 것으로 본다(최근 실행부터 보여 줌)
  const queryText = () => (input.value === input.dataset.selectedLabel ? "" : input.value.trim());

  function render() {
    const opts = st.items.map((r, i) => h("li", { id: optId(i), role: "option", class: "combo-opt", "aria-selected": String(i === st.active), "data-i": i },
      h("span", { class: "combo-q", text: r.question || "질문 없음" }),
      h("span", { class: "combo-meta", text: [fmtTime(r.created_at), r.status === "ok" ? null : statusLabel(r.status), fmtShort(r.total_ms), r.experiment_id ? "실험 실행" : null].filter(Boolean).join(" · ") })));
    if (!st.items.length) opts.push(h("li", { class: "combo-empty", role: "presentation", text: "조건에 맞는 실행이 없습니다." }));
    if (hasMore()) opts.push(h("li", { id: optId(st.items.length), role: "option", class: "combo-more", "data-more": "1", "aria-selected": String(st.active === st.items.length), text: `더 보기 (${(st.total - st.items.length).toLocaleString("ko")}건 남음)` }));
    list.replaceChildren(...opts);
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    if (st.active >= 0) {
      input.setAttribute("aria-activedescendant", optId(st.active));
      const act = el(optId(st.active));
      if (act) {
        if (act.offsetTop < list.scrollTop) list.scrollTop = act.offsetTop;
        else if (act.offsetTop + act.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = act.offsetTop + act.offsetHeight - list.clientHeight;
      }
    } else input.removeAttribute("aria-activedescendant");
  }

  async function search(append = false) {
    const req = ++st.req;
    const offset = append ? st.items.length : 0;
    try {
      const { data, total } = await apiRequest(`/runs?${qs({ limit: 20, offset, source: el("cmp-source").value, search: queryText() })}`, { withTotal: true });
      if (req !== st.req || document.activeElement !== input) return;
      for (const r of data) compareRunCache.set(r.run_id, r);
      st.items = append ? [...st.items, ...data] : data;
      st.total = total;
      if (!append) st.active = st.items.length ? 0 : -1;
      render();
    } catch (err) {
      if (req !== st.req) return;
      list.replaceChildren(h("li", { class: "combo-empty", role: "presentation", text: err.message }));
      list.hidden = false;
    }
  }

  function choose(i) {
    if (i === st.items.length && hasMore()) {
      search(true);
      return;
    }
    const run = st.items[i];
    if (!run) return;
    setCompareRun(slot, run);
    close();
  }

  input.addEventListener("focus", () => {
    input.select();
    search();
  });
  input.addEventListener("input", () => {
    clearTimeout(st.timer);
    st.timer = setTimeout(() => search(), 200);
  });
  input.addEventListener("keydown", (e) => {
    const last = st.items.length - (hasMore() ? 0 : 1);
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (list.hidden) search();
      else { st.active = Math.min(last, st.active + 1); render(); }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (!list.hidden) { st.active = Math.max(0, st.active - 1); render(); }
    } else if (e.key === "Enter") {
      if (!list.hidden && st.active >= 0) { e.preventDefault(); choose(st.active); }
    } else if (e.key === "Escape") {
      if (!list.hidden) {
        e.preventDefault();
        e.stopPropagation();
        close();
        input.value = input.dataset.selectedLabel || "";
      }
    }
  });
  list.addEventListener("mousedown", (e) => e.preventDefault()); // 목록을 눌러도 입력칸 포커스를 유지
  list.addEventListener("click", (e) => {
    const li = e.target.closest("[role=option]");
    if (li) choose(li.dataset.more ? st.items.length : Number(li.dataset.i));
  });
  input.addEventListener("blur", () => {
    st.req += 1; // 늦게 온 검색 결과는 버린다
    close();
    input.value = input.dataset.selectedLabel || "";
  });
}

function openTraceDetail(traceId) {
  return whileLoading(el("trace-detail").closest(".detail-pane"), () => openTraceDetailNow(traceId));
}

async function openTraceDetailNow(traceId) {
  state.selectedTraceId = traceId;
  markListSelected("trace-list", traceId);
  setRouteParams({ trace: traceId });
  setStatus("trace-detail-status", "불러오는 중…", "loading");
  el("trace-detail").hidden = true;
  try {
    const stages = await apiRequest(`/traces/${encodeURIComponent(traceId)}`);
    if (traceId !== state.selectedTraceId) return;
    state.selectedStages = stages;
    el("trace-stage-detail").hidden = true;
    if (!stages.length) {
      setStatus("trace-detail-status", "해당 Trace의 단계를 찾을 수 없습니다.");
      return;
    }
    const traceRow = state.traces.find((t) => t.trace_id === traceId) || { trace_id: traceId, stage_type: stages[0]?.stage_type };
    el("trace-detail-title").textContent = traceTitle(traceRow);
    el("trace-detail-title").setAttribute("data-tip", traceId);
    const wall = Math.max(...stages.map((st) => Date.parse(st.end_time) || 0)) - Math.min(...stages.map((st) => Date.parse(st.start_time) || Infinity));
    const cacheUsed = stages.filter((st) => st.cache_hit !== null && st.cache_hit !== undefined);
    const cacheHits = cacheUsed.filter((st) => st.cache_hit === 1);
    const cacheText = cacheUsed.length
      ? ` · 캐시 적중 ${cacheHits.length}/${cacheUsed.length}단계${cacheHits.length ? ` (약 ${fmtShort(cacheHits.reduce((n, st) => n + (st.cache_saved_ms || 0), 0))} 절약)` : ""}`
      : "";
    el("trace-detail-meta").textContent = `${stages.length}단계 · 전체 ${fmtMs(wall)} · ${fmtTime(stages[0].start_time)}${cacheText}`;

    const t0 = Math.min(...stages.map((st) => Date.parse(st.start_time)));
    const depthOf = (st) => {
      let depth = 0;
      let parent = st.parent_stage_id;
      while (parent && depth < 5) {
        depth += 1;
        parent = stages.find((x) => x.stage_id === parent)?.parent_stage_id;
      }
      return depth;
    };
    renderWaterfall(el("trace-stage-list"), stages.map((st) => ({
      label: stageLabel(st.stage_name),
      ms: st.duration_ms,
      start: Date.parse(st.start_time) - t0,
      depth: depthOf(st),
      err: st.status === "error",
      cache: st.cache_hit === 1,
      tip: `${stageLabel(st.stage_name)} (${st.stage_name})\n${statusLabel(st.status)} · ${fmtMs(st.duration_ms)}${st.cache_hit === 1 ? `\n캐시 적중 · 약 ${fmtShort(st.cache_saved_ms || 0)} 절약` : ""}`,
    })), { onSelect: (idx) => selectTraceStage(idx, true), selected: 0, collapseAfter: 12 });

    el("trace-detail").hidden = false; // 그래프가 폭을 잴 수 있도록 먼저 보이게 한다(로딩 중이라 화면엔 아직 안 보임)
    state.selectedStageCode = stages[0].stage_name;
    renderTraceGraph(el("trace-graph"), stages, { onSelect: (index) => selectTraceStage(index, true) });
    selectTraceStage(0);
    setStatus("trace-detail-status");
  } catch (err) {
    if (traceId === state.selectedTraceId) setStatus("trace-detail-status", err.message, "error");
  }
}

// 고정된 흐름 위에 이번 Trace의 단계를 얹는다. 쓰지 않은 단계도 점선으로 남겨 Trace끼리 모양이 같다.
const TRACE_FLOWS = {
  online: {
    root: "rag_pipeline",
    nodes: [
      { code: "query_processing", col: 0, row: "mid" },
      { code: "query_embedding", col: 1, row: "top" },
      { code: "dense_retrieval", col: 2, row: "top" },
      { code: "bm25_retrieval", col: 2, row: "bottom" },
      { code: "rrf_fusion", col: 3, row: "mid" },
      { code: "reranking", col: 4, row: "mid" },
      { code: "context_assembly", col: 5, row: "mid" },
      { code: "prompt_construction", col: 6, row: "mid" },
      { code: "llm_generation", col: 7, row: "mid" },
      { code: "citation_validation", col: 8, row: "mid" },
    ],
    edges: [
      ["query_processing", "query_embedding"], ["query_embedding", "dense_retrieval"], ["query_processing", "bm25_retrieval"],
      ["dense_retrieval", "rrf_fusion"], ["bm25_retrieval", "rrf_fusion"], ["rrf_fusion", "reranking"],
      ["reranking", "context_assembly"], ["context_assembly", "prompt_construction"],
      ["prompt_construction", "llm_generation"], ["llm_generation", "citation_validation"],
    ],
  },
  offline: {
    root: "build_index",
    nodes: [
      { code: "pdf_parsing", col: 0, row: "mid" },
      { code: "chunking", col: 1, row: "mid" },
      { code: "embedding", col: 2, row: "mid" },
      { code: "vector_indexing", col: 3, row: "mid" },
    ],
    edges: [["pdf_parsing", "chunking"], ["chunking", "embedding"], ["embedding", "vector_indexing"]],
  },
};

const TRACE_TOTALS = new Set(["rag_pipeline", "build_index", "workbench_step"]);

function traceTotalNames(stages) {
  const parents = new Set(stages.map((stage) => stage.parent_stage_id).filter(Boolean));
  return new Set(stages.filter((stage) => TRACE_TOTALS.has(stageKind(stage.stage_name))
    || (!stage.operator && !stage.parent_stage_id && parents.has(stage.stage_id))).map((stage) => stage.stage_name));
}

/** 새 Trace: 단계마다 기록된 depends_on(앞 단계)으로 DAG 를 그린다. 열 = 가장 긴 경로 깊이 */
function recordedFlow(stages, totals) {
  const root = stages.find((st) => !st.parent_stage_id && totals.has(st.stage_name))?.stage_name;
  const names = [...new Set(stages.map((st) => st.stage_name))].filter((n) => !totals.has(n));
  const deps = new Map(names.map((n) => [n, new Set()]));
  for (const st of stages) {
    if (totals.has(st.stage_name)) continue;
    for (const d of st.depends_on || []) if (d !== root && deps.has(d) && d !== st.stage_name) deps.get(st.stage_name).add(d);
  }
  const depth = new Map();
  const visit = (n, seen = new Set()) => {
    if (depth.has(n)) return depth.get(n);
    if (seen.has(n)) return 0;
    seen.add(n);
    const d = Math.max(-1, ...[...deps.get(n)].map((p) => visit(p, seen))) + 1;
    depth.set(n, d);
    return d;
  };
  names.forEach((n) => visit(n));
  const perCol = new Map();
  const nodes = names.map((code) => {
    const col = depth.get(code);
    const row = perCol.get(col) || 0;
    perCol.set(col, row + 1);
    return { code, col, row };
  });
  for (const n of nodes) n.rows = perCol.get(n.col);
  const edges = names.flatMap((n) => [...deps.get(n)].map((d) => [d, n]));
  return { root, nodes, edges, grouped: new Set(), recorded: true };
}

function traceFlow(stages, totals) {
  if (stages.some((st) => Array.isArray(st.depends_on))) return recordedFlow(stages, totals);
  const codes = new Set(stages.map((st) => st.stage_name));
  const base = TRACE_FLOWS.offline.nodes.some((n) => codes.has(n.code)) || codes.has("build_index") ? TRACE_FLOWS.offline : TRACE_FLOWS.online;
  const nodes = base.nodes.map((n) => ({ ...n }));
  const edges = base.edges.map((e) => [...e]);
  // 흐름에 없는 단계는 뒤에 이어 붙인다. 많으면(4개 이상) '기타' 하나로 묶는다
  let col = Math.max(...nodes.map((n) => n.col));
  let prev = nodes[nodes.length - 1].code;
  const extras = [...new Set(stages.map((st) => st.stage_name))]
    .filter((code) => !totals.has(code) && !nodes.some((n) => n.code === code));
  const grouped = extras.length > 3 ? new Set(extras) : new Set();
  const chain = grouped.size ? ["__other"] : extras;
  for (const code of chain) {
    col += 1;
    nodes.push({ code, col, row: "mid", label: code === "__other" ? `기타 ${grouped.size}종` : null });
    edges.push([prev, code]);
    prev = code;
  }
  return { root: base.root, nodes, edges, grouped };
}

function renderTraceGraph(container, stages, { onSelect }) {
  const totals = traceTotalNames(stages);
  const flow = traceFlow(stages, totals);
  if (!flow.nodes.length) {
    container.replaceChildren(h("p", { class: "chart-empty", text: "단계 기록이 없습니다." }));
    el("trace-scroll-hint").hidden = true;
    return;
  }
  // 같은 단계가 여러 번(예: PDF마다 파싱)이면 시간을 합치고 횟수를 센다
  const byCode = new Map();
  state.traceGrouped = flow.grouped;
  stages.forEach((st, index) => {
    const code = flow.grouped.has(st.stage_name) ? "__other" : st.stage_name;
    const prev = byCode.get(code);
    if (!prev) {
      byCode.set(code, { ...st, stage_name: code, duration_ms: Number(st.duration_ms) || 0, count: 1, index,
        cache_saved_ms: st.cache_saved_ms || 0 });
    } else {
      prev.duration_ms += Number(st.duration_ms) || 0;
      prev.count += 1;
      if (st.status === "error") prev.status = "error";
      prev.cache_hit = prev.cache_hit === 1 && st.cache_hit === 1 ? 1 : (prev.cache_hit ?? st.cache_hit);
      prev.cache_saved_ms += st.cache_saved_ms || 0;
    }
  });
  const root = byCode.get(flow.root);
  const total = Number(root?.duration_ms) || stages.filter((st) => !totals.has(st.stage_name))
    .reduce((sum, st) => sum + (Number(st.duration_ms) || 0), 0);
  const elapsed = new Map();
  for (const stage of stages) {
    if (totals.has(stage.stage_name) || !(stage.duration_ms > 0)) continue;
    elapsed.set(stage.stage_name, (elapsed.get(stage.stage_name) || 0) + Number(stage.duration_ms));
  }
  const slowest = [...elapsed].reduce((best, entry) => !best || entry[1] > best[1] ? entry : best, null)?.[0];
  const slowCode = flow.grouped.has(slowest) ? "__other" : slowest;
  const cols = Math.max(...flow.nodes.map((n) => n.col)) + 1;
  const parallel = flow.nodes.some((n) => n.row !== "mid");
  const maxRows = flow.recorded ? Math.max(1, ...flow.nodes.map((n) => n.rows)) : (parallel ? 2 : 1);

  mountChart(container, (cw) => {
    const W = Math.max(cw, cols * 96);
    el("trace-scroll-hint").hidden = W <= cw;
    const slot = (W - 4) / cols;
    const nodeW = Math.min(132, slot - 22);
    const nodeH = 58;
    const top = 6;
    const gap = 16;
    const bottom = top + (maxRows - 1) * (nodeH + gap);
    const mid = (top + bottom) / 2;
    const H = bottom + nodeH + 6;
    const pos = (n) => {
      const x = 2 + n.col * slot + (slot - nodeW) / 2;
      if (typeof n.row === "number") return { x, y: top + ((maxRows - n.rows) / 2 + n.row) * (nodeH + gap) };
      return { x, y: n.row === "top" ? top : (n.row === "bottom" ? bottom : mid) };
    };
    const svg = sv("svg", { width: W, height: H, role: "group", "aria-label": "파이프라인 흐름 (단계를 누르면 입출력이 열립니다)" });
    const defs = sv("defs");
    for (const [id, cls] of [["arrow", "arrow"], ["arrow-ghost", "arrow ghost"]]) {
      const marker = sv("marker", { id: `tg-${id}`, viewBox: "0 0 8 8", refX: 7, refY: 4, markerWidth: 7, markerHeight: 7, orient: "auto" });
      marker.append(sv("path", { class: cls, d: "M0,0 L8,4 L0,8 Z" }));
      defs.append(marker);
    }
    svg.append(defs);

    const nodeOf = new Map(flow.nodes.map((n) => [n.code, n]));
    for (const [from, to] of flow.edges) {
      const a = pos(nodeOf.get(from));
      const b = pos(nodeOf.get(to));
      const live = byCode.has(from) && byCode.has(to);
      const x1 = a.x + nodeW;
      const y1 = a.y + nodeH / 2;
      const x2 = b.x - 2;
      const y2 = b.y + nodeH / 2;
      const mx = (x1 + x2) / 2;
      svg.append(sv("path", {
        class: `edge ${live ? "" : "ghost"}`,
        d: `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`,
        "marker-end": `url(#tg-${live ? "arrow" : "arrow-ghost"})`,
      }));
    }

    for (const n of flow.nodes) {
      const st = byCode.get(n.code);
      const { x, y } = pos(n);
      const ms = Number(st?.duration_ms) || 0;
      const share = total > 0 ? Math.min(1, ms / total) : 0;
      const err = st?.status === "error";
      const cachedNode = st?.cache_hit === 1;
      const slow = n.code === slowCode;
      const cls = ["trace-node", st ? "" : "ghost", err ? "err" : "", slow ? "slow" : "", cachedNode ? "cached" : ""].join(" ").trim();
      const nodeLabel = n.label || stageLabel(n.code);
      const g = sv("g", {
        class: cls, "data-code": n.code,
        tabindex: st ? 0 : null, role: st ? "button" : null,
        "aria-label": st ? `${nodeLabel}, ${statusLabel(st.status)}, ${fmtMs(ms)}` : null,
        "data-tip": st
          ? `${nodeLabel} (${n.code === "__other" ? [...flow.grouped].slice(0, 6).join(", ") + (flow.grouped.size > 6 ? " …" : "") : n.code})\n${statusLabel(st.status)} · ${fmtMs(ms)}${st.count > 1 ? ` (${st.count}회 합계)` : ""} · 전체의 ${Math.round(share * 100)}%${slow ? `\n가장 오래 걸린 단계 · ${stageLabel(slowest)}` : ""}${cachedNode ? `\n캐시 적중 · 약 ${fmtShort(st.cache_saved_ms || 0)} 절약` : ""}`
          : `${nodeLabel} — 이번 실행에서 쓰지 않은 단계`,
      });
      g.append(sv("rect", { class: "node-box", x, y, width: nodeW, height: nodeH, rx: 6 }));
      const fs = nodeW < 88 ? 11 : 12;
      g.append(sv("text", { class: "n-label", x: x + 9, y: y + 19, "font-size": fs }, `${err ? "× " : ""}${nodeLabel}`));
      g.append(sv("text", { class: "n-sub", x: x + 9, y: y + 36 }, st ? `${fmtShort(ms)}${st.count > 1 ? ` · ${st.count}회` : ""}` : "안 씀"));
      if (cachedNode) g.append(sv("text", { class: "n-cache", x: x + nodeW - 7, y: y + 14, "text-anchor": "end" }, "캐시"));
      if (st) {
        g.append(sv("rect", { class: "share-bg", x: x + 9, y: y + nodeH - 12, width: nodeW - 18, height: 4, rx: 2 }));
        g.append(sv("rect", { class: "share", x: x + 9, y: y + nodeH - 12, width: Math.max(1.5, (nodeW - 18) * share), height: 4, rx: 2 }));
        const pick = () => onSelect(st.index);
        g.addEventListener("click", pick);
        g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
      }
      svg.append(g);
    }
    container.replaceChildren(svg);
    markTraceGraphSelected(container, state.selectedStageCode);
  });
}

function markTraceGraphSelected(container, code) {
  const target = state.traceGrouped?.has(code) ? "__other" : code;
  for (const g of container.querySelectorAll(".trace-node")) g.classList.toggle("selected", g.dataset.code === target);
}

/** 흐름도·시간 막대·입출력 상세가 같은 단계를 가리키게 한다 */
function selectTraceStage(idx, reveal = false) {
  const stages = state.selectedStages;
  const st = stages[idx];
  if (!st) return;
  state.selectedStageCode = st.stage_name;
  renderStageDetail(st);
  const rowEl = el("trace-stage-list").querySelectorAll(".wf-row")[idx];
  if (rowEl?.hidden) el("trace-stage-list").expandAll();
  el("trace-stage-list").querySelectorAll(".wf-row").forEach((row, i) => {
    if (i === idx) row.setAttribute("aria-current", "true"); else row.removeAttribute("aria-current");
  });
  markTraceGraphSelected(el("trace-graph"), st.stage_name);
  if (reveal) revealCompactDetail("stage-name-title");
}

function renderStageDetail(st) {
  el("trace-stage-detail").hidden = false;
  el("stage-name-title").textContent = stageLabel(st.stage_name);
  el("stage-name-title").setAttribute("data-tip", st.stage_name);
  el("stage-status-tag").className = `tag ${statusCls(st.status)}`;
  el("stage-status-tag").textContent = statusLabel(st.status);
  el("stage-dur-tag").textContent = fmtMs(st.duration_ms);
  const cacheTag = el("stage-cache-tag");
  const cacheable = CACHEABLE_STAGES.has(stageKind(st.stage_name)) || st.cache_hit !== null && st.cache_hit !== undefined;
  cacheTag.hidden = !cacheable && (st.cache_hit === null || st.cache_hit === undefined);
  cacheTag.className = `tag ${st.cache_hit === 1 ? "tag-ok" : ""}`;
  cacheTag.textContent = st.cache_hit === 1 ? `캐시 적중 · 약 ${fmtShort(st.cache_saved_ms || 0)} 절약`
    : st.cache_hit === 0 ? "캐시 미적중 (저장함)" : "캐시 안 씀";
  cacheTag.setAttribute("data-tip", st.cache_key ? `캐시 키 ${st.cache_key}` : "");

  // Artifact links from input_reference / output_reference / artifacts
  const artWrap = el("stage-artifact-links");
  artWrap.replaceChildren();
  const artifactPaths = new Set();
  if (st.input_reference?.artifact) artifactPaths.add(st.input_reference.artifact);
  if (st.output_reference?.artifact) artifactPaths.add(st.output_reference.artifact);
  for (const p of st.artifacts || []) artifactPaths.add(p);

  for (const path of artifactPaths) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-sm mono";
    btn.textContent = `산출물 열기 · ${path.split("/").pop()}`;
    btn.setAttribute("data-tip", path);
    btn.setAttribute("aria-haspopup", "dialog");
    btn.addEventListener("click", () => openArtifactPreview(path));
    artWrap.append(btn);
  }

  el("stage-input-json").textContent = JSON.stringify(st.input_reference ?? {}, null, 2);
  el("stage-output-json").textContent = JSON.stringify(st.output_reference ?? {}, null, 2);
  el("stage-config-json").textContent = JSON.stringify(st.config_snapshot ?? {}, null, 2);

  el("stage-error-wrap").hidden = !st.error_message;
  if (st.error_message) el("stage-error-text").textContent = st.error_message;
  renderStageView(st);
}

// 큰 입력·출력은 Tracer가 산출물 파일로 빼 두므로({"artifact": 경로}) 불러와서 펼친다.

/** 입력·출력 참조 → {data, summary, artifact} */
async function loadStageRef(ref) {
  if (!ref) return { data: null, summary: null };
  if (ref.artifact) {
    try {
      const item = await apiRequest(`/artifacts/item?${qs({ path: ref.artifact })}`);
      return { data: item.data, summary: ref.summary || null, artifact: ref.artifact };
    } catch (err) {
      return { data: null, summary: ref.summary || null, artifact: ref.artifact, error: err.message };
    }
  }
  if ("inline" in ref) return { data: ref.inline, summary: ref.summary || null };
  return { data: null, summary: ref };  // 출력 없이 요약만 남긴 단계
}

function factsList(pairs) {
  const rows = pairs.filter(([, v]) => v !== undefined && v !== null && v !== "" && !(Array.isArray(v) && !v.length));
  if (!rows.length) return null;
  return h("dl", { class: "facts stage-facts" }, ...rows.map(([k, v]) => h("div", {},
    h("dt", { text: k }), h("dd", { text: Array.isArray(v) ? v.join(", ") : (typeof v === "object" ? JSON.stringify(v) : String(v)) }))));
}

function viewSection(title, ...children) {
  const kids = children.flat().filter(Boolean);
  if (!kids.length) return null;
  return h("section", { class: "stage-section" }, h("h4", { class: "sub-label", text: title }), ...kids);
}

const ROLE_LABELS = { system: "System", user: "User", assistant: "Assistant" };

/** LLM 메시지(system/user/assistant)를 역할별 블록으로 */
function messagesView(messages) {
  if (!Array.isArray(messages) || !messages.length) return null;
  return h("div", { class: "msg-list" }, ...messages.map((m) => h("div", { class: `msg msg-${m.role}` },
    h("div", { class: "msg-role" }, ROLE_LABELS[m.role] || m.role, h("span", { class: "faint small", text: ` · ${(m.content || "").length.toLocaleString("ko")}자` })),
    h("pre", { class: "msg-body", text: m.content || "" }))));
}

/** 청크 목록 → 카드(순위·점수·출처·본문·벡터/PDF 바로가기). 본문이나 출처가 빠진 예전 기록은 출처 API로 채운다 */
async function chunkCards(items, { iv, full = false } = {}) {
  const list = (items || []).filter((r) => r && (r.chunk_id || typeof r === "string")).slice(0, 40)
    .map((r) => (typeof r === "string" ? { chunk_id: r } : r));
  if (!list.length) return [];
  const needs = list.filter((r) => !r.text || !r.source_file || r.vector_row == null);
  let prov = new Map();
  if (iv && needs.length) {
    try {
      const params = new URLSearchParams();
      for (const r of needs) params.append("chunk_id", r.chunk_id);
      prov = new Map((await apiRequest(`/indexes/${encodeURIComponent(iv)}/provenance?${params}`)).map((p) => [p.chunk.chunk_id, p]));
    } catch {
      prov = new Map();
    }
  }
  return list.map((r, i) => {
    const p = prov.get(r.chunk_id);
    const c = p ? { ...p.chunk, vector_row: p.vector_row } : {};
    const hit = {
      ...c, ...r,
      source_file: r.source_file || c.source_file,
      pdf_pages: r.pdf_pages || c.pdf_pages,
      pdf_page: r.pdf_page ?? r.pdf_pages?.[0] ?? c.pdf_pages?.[0],
      vector_row: r.vector_row ?? c.vector_row,
      applicable_models: r.applicable_models || r.models || c.applicable_models,
      model_scope_basis: r.model_scope_basis || c.model_scope_basis,
      section_path: r.section_path || c.section_path,
      char_start: r.char_start ?? c.char_start,
      char_end: r.char_end ?? c.char_end,
    };
    const score = r.score ?? r.rerank_score ?? r.rrf_score;
    const text = r.text || c.text || "";
    const extraMeta = [
      r.token_count ? `${r.token_count} tok` : null,
      r.ranks ? `순위 ${Object.entries(r.ranks).map(([k, v]) => `${k} ${v ?? "-"}`).join(" / ")}` : null,
      r.original_rank ? `원래 ${r.original_rank}위${r.rank_change ? ` (${r.rank_change > 0 ? "+" : ""}${r.rank_change})` : ""}` : null,
    ].filter(Boolean);
    return makeRow({
      rank: r.rank ?? r.final_rank ?? r.new_rank ?? i + 1,
      title: r.section_title || r.section || c.section_title || r.chunk_id,
      tip: r.chunk_id,
      aside: score != null ? h("span", { class: "mono small", text: Number(score).toFixed(4) }) : null,
      meta: [hit.source_file, hit.pdf_page ? `p.${hit.pdf_page}` : null, ...extraMeta].filter(Boolean).join(" · "),
      extra: provenanceLine(hit, iv),
      body: full ? null : text,
    }, full && text ? h("pre", { class: "chunk-full", text }) : null);
  });
}

function listOf(cards, note) {
  if (!cards.length) return null;
  return [note ? h("p", { class: "small faint", text: note }) : null, h("ol", { class: "rows compact" }, ...cards)];
}

/** 같은 Trace 의 다른 단계 출력 (예전 기록에서 LLM 입력 프롬프트를 찾을 때) */
async function siblingOutput(stageName) {
  const sib = (state.selectedStages || []).find((x) => x.stage_name === stageName);
  return sib ? (await loadStageRef(sib.output_reference)).data : null;
}

async function renderStageView(st) {
  const box = el("stage-view");
  const token = (state.stageViewReq = (state.stageViewReq || 0) + 1);
  box.replaceChildren(h("p", { class: "small faint", text: "내용을 불러오는 중…" }));
  const [input, output] = await Promise.all([loadStageRef(st.input_reference), loadStageRef(st.output_reference)]);
  if (token !== state.stageViewReq) return;
  // 원시 JSON 에도 파일 경로 대신 실제 내용을 보여 준다
  const rawText = (ref) => (ref.data !== null ? JSON.stringify(ref.data, null, 2) + (ref.artifact ? `\n\n// 산출물: ${ref.artifact}` : "")
    : JSON.stringify(ref.summary ?? {}, null, 2));
  el("stage-input-json").textContent = rawText(input);
  el("stage-output-json").textContent = rawText(output);

  const trace = state.traces.find((t) => t.trace_id === state.selectedTraceId);
  const iv = trace?.index_version || st.config_snapshot?.index_version;
  const inp = input.data || {};
  const outp = output.data || {};
  const sum = output.summary || outp.summary || {};
  const parts = [];
  const name = stageKind(st.stage_name);

  if (name === "rag_pipeline") {
    parts.push(viewSection("질문", h("p", { class: "stage-question", text: inp.question || "-" })),
      factsList([["설정 해시", st.config_snapshot?.config_hash], ["인덱스", iv ? indexLabel(iv) : null]]));
  } else if (name === "query_processing") {
    parts.push(viewSection("질문 처리", factsList([
      ["원문", outp.raw_question || inp.question], ["정규화", outp.normalized], ["찾은 모델명", outp.detected_models],
      ["모델 필터", outp.model_filter?.length ? outp.model_filter : "없음"], ["검색 결과 수", outp.top_k]])),
    outp.steps?.length ? viewSection("적용한 연산자", h("ol", { class: "rows compact" }, ...outp.steps.map((x, i) => makeRow({
      rank: i + 1, title: x.label || x.op, meta: x.before === x.after ? "질문 그대로" : `${x.before} → ${x.after}`,
    })))) : null);
  } else if (name === "query_embedding") {
    parts.push(viewSection("질문 임베딩", factsList([
      ["임베딩 입력", inp.text], ["모델", sum.model], ["차원", sum.dim], ["노름", sum.norm],
      ["벡터 앞 8개 값", Array.isArray(sum.head) ? sum.head.map((x) => Number(x).toFixed(4)).join("  ") : null]])));
  } else if (["dense_retrieval", "bm25_retrieval", "rrf_fusion", "weighted_fusion", "result_fusion", "reranking", "expand_parent",
    "expand_section", "expand_neighbors", "mmr", "limit", "min_score"].includes(name) || st.operator?.startsWith("post.")
    || st.operator?.startsWith("retrieve.") || st.operator?.startsWith("fuse.")) {
    let results = outp.results;
    if (!results && name === "rrf_fusion") results = outp.fused;
    if (!results && name === "reranking") results = (outp.rerank || []).map((x) => ({ ...x, rank: x.new_rank, score: x.rerank_score }));
    const facts = factsList([
      ["질문 토큰", outp.query_tokens], ["필터", inp.filter?.length ? inp.filter : null], ["요청 수", inp.top_k],
      ["벡터 검색", outp.request ? `${outp.request.collection} · top_k ${outp.request.top_k}${outp.request.exact ? " · 정확 검색" : ""}` : null],
      ["대상 인덱스", inp.index],
      ["범위", inp.scope ? `'${inp.scope.from}' 결과 안 · ${inp.scope.level} 계층 ${inp.scope.n_allowed}개` : null],
      ["입력 후보", inp.candidates ? `${inp.candidates.length}개` : null],
      ["합친 목록", inp.dense ? `벡터 ${inp.dense.length} · BM25 ${inp.bm25.length}` : null],
    ]);
    const expanded = (results || []).some((r) => r.expanded_from?.length);
    const cards = await chunkCards(results, { iv });
    parts.push(facts, viewSection(`결과 청크 (${(results || []).length}건)`, listOf(cards, [
      iv ? `인덱스 ${indexLabel(iv)}` : "", expanded ? "확장 전 청크는 '원래 결과'에 있습니다" : "",
    ].filter(Boolean).join(" · "))));
  } else if (name === "context_assembly") {
    const included = await chunkCards(outp.included, { iv, full: true });
    const excluded = (outp.excluded || []).map((e) => h("li", { class: "row no-rank" },
      h("div", { class: "row-main" }, h("span", { class: "row-title mono small", text: e.chunk_id }), h("span", { class: "row-meta", text: e.reason }))));
    parts.push(factsList([["넣은 청크", sum.included ?? included.length], ["뺀 청크", sum.excluded ?? excluded.length], ["문맥 토큰", sum.tokens]]),
      viewSection("LLM에 넣은 문맥", listOf(included)),
      excluded.length ? viewSection("뺀 청크와 이유", h("ul", { class: "rows compact" }, ...excluded)) : null);
  } else if (name === "prompt_construction") {
    const labels = Object.entries(outp.labels || {});
    parts.push(viewSection("프롬프트 메시지", messagesView(outp.messages)),
      labels.length ? viewSection("인용 라벨 → 청크", factsList(labels.map(([k, v]) => [k, typeof v === "object" ? v.chunk_id || JSON.stringify(v) : v]))) : null);
  } else if (name === "llm_generation") {
    // 예전 기록은 입력에 메시지 수만 있으므로, 요청 본문이나 프롬프트 단계 출력에서 찾는다
    const messages = inp.messages || outp.request?.messages || (await siblingOutput("prompt_construction"))?.messages;
    if (token !== state.stageViewReq) return;
    const usage = outp.usage || {};
    parts.push(
      viewSection("답변", h("pre", { class: "answer-box", text: outp.answer || "(답변 없음)" })),
      factsList([
        ["모델", [st.config_snapshot?.provider, st.config_snapshot?.model].filter(Boolean).join(" · ")],
        ["토큰", usage.input != null ? `${usage.input} → ${usage.output}` : null],
        ["비용", outp.cost_usd != null ? `$${Number(outp.cost_usd).toFixed(6)}` : (sum.cost_usd != null ? `$${sum.cost_usd}` : "미설정")],
        ["지연", outp.latency_ms != null ? fmtMs(outp.latency_ms) : (sum.latency_ms != null ? fmtMs(sum.latency_ms) : null)],
        ["캐시", outp.cached ? "캐시된 응답" : null],
        ["temperature", st.config_snapshot?.temperature], ["최대 출력 토큰", st.config_snapshot?.max_output_tokens],
        ["메모", outp.notes],
      ]),
      messages ? h("details", { class: "details-block", open: true },
        h("summary", { text: `프롬프트 (${messages.length}개 메시지)` }),
        messagesView(messages)) : null);
  } else if (name === "citation_validation") {
    const cites = (outp.citations || []).map((c) => h("li", { class: "row no-rank" }, h("div", { class: "row-main" },
      h("div", { class: "row-head" }, h("span", { class: "row-title", text: `${c.label || ""} ${c.chunk_id || ""}`.trim() }),
        makeTag(c.exists_in_context ? "문맥에 있음" : "문맥에 없음", c.exists_in_context ? "tag-ok" : "tag-err")),
      h("span", { class: "row-meta", text: [c.source_file, c.pdf_page ? `p.${c.pdf_page}` : null].filter(Boolean).join(" · ") }))));
    parts.push(factsList([["결과", outp.status ? statusLabel(outp.status) : sum.status], ["메모", outp.notes]]),
      viewSection("검증한 답변", h("pre", { class: "answer-box", text: inp.answer || "" })),
      cites.length ? viewSection(`인용 (${cites.length})`, h("ul", { class: "rows compact" }, ...cites)) : null);
  } else if (name === "pdf_parsing") {
    const doc = outp.document || {};
    parts.push(factsList([["파일", inp.file], ["제목", doc.title], ["쪽 수", sum.pages ?? doc.page_count], ["실패한 쪽", sum.failed_pages],
      ["문서 모델", sum.document_models], ["파싱 시간", sum.parse_ms_total != null ? fmtMs(sum.parse_ms_total) : null]]),
      inp.file ? h("p", {}, pdfLink(inp.file, 1)) : null);
  } else if (name === "chunking") {
    if (outp.levels) {
      for (const [lv, info] of Object.entries(outp.levels)) {
        parts.push(viewSection(`계층 '${lv}'`, factsList(Object.entries(info.stats || {}).filter(([, v]) => typeof v !== "object")),
          listOf(await chunkCards(info.first_chunks, {}), "처음 몇 개 청크")));
      }
    } else {
      parts.push(factsList(Object.entries(sum).filter(([, v]) => typeof v !== "object").map(([k, v]) => [k, v])),
        viewSection("처음 몇 개 청크", listOf(await chunkCards(outp.first_chunks, {}))));
    }
  } else if (name === "index_text") {
    parts.push(factsList(Object.entries(sum).filter(([, v]) => typeof v !== "object")),
      viewSection("색인한 텍스트 예시", ...(outp.examples || []).map((x) => h("div", { class: "msg" },
        h("div", { class: "msg-role mono", text: x.chunk_id }), h("pre", { class: "msg-body", text: x.text })))));
  } else {
    const flat = Object.entries({ ...sum, ...(typeof outp === "object" && !Array.isArray(outp) ? outp : {}) })
      .filter(([, v]) => v === null || typeof v !== "object" || Array.isArray(v));
    parts.push(factsList(flat));
  }
  if (token !== state.stageViewReq) return;
  if (input.error || output.error) parts.unshift(h("p", { class: "notice", text: `산출물을 불러오지 못했습니다: ${input.error || output.error}` }));
  const shown = parts.flat().filter(Boolean);
  box.replaceChildren(...(shown.length ? shown : [h("p", { class: "small faint", text: "요약할 내용이 없습니다. 원시 데이터를 보세요." })]));
}

async function loadRunComparison() {
  const idA = el("cmp-run-a").value;
  const idB = el("cmp-run-b").value;
  if (!idA || !idB) {
    setStatus("cmp-status", "비교할 두 실행을 선택하세요.", "error");
    return;
  }
  setStatus("cmp-status", "불러오는 중…", "loading");
  try {
    const [a, b] = await Promise.all([
      apiRequest(`/runs/${encodeURIComponent(idA)}`),
      apiRequest(`/runs/${encodeURIComponent(idB)}`),
    ]);
    const totalMax = Math.max(sumTimings(a.result), sumTimings(b.result));
    const scoreMax = Math.max(0, ...[a, b].flatMap((d) => (d.result?.retrieval || []).map((hh) => Number(hh.score) || 0)));
    if (a.run) setCompareRun("a", a.run);
    if (b.run) setCompareRun("b", b.run);
    renderCompareTable(a, b);
    renderCompareSections(a, b, totalMax, scoreMax);
    el("cmp-grid").hidden = false;
    setRouteParams({ a: idA, b: idB });
    setStatus("cmp-status");
  } catch (err) {
    setStatus("cmp-status", err.message, "error");
  }
}

function sumTimings(result) {
  return Math.max(0, ...timingsToStages(result?.stage_timings_ms).map((st) => (st.start || 0) + st.ms));
}

function compareFields(data) {
  const run = data.run || {};
  const res = data.result || {};
  return [
    { label: "질문", value: run.question },
    { label: "상태", value: statusLabel(run.status) },
    { label: "총 시간", value: fmtMs(run.total_ms) },
    { label: "인덱스", value: indexLabel(run.index_version), key: run.index_version, onlyIfNeeded: true },
    { label: "검색", value: retrievalLabel(res.config), config: true },
    { label: "Top-K", value: Array.isArray(res.config?.retrieval) ? res.config.retrieval.slice(-1)[0]?.top_k : res.config?.retrieval?.top_k, config: true },
    { label: "후처리", value: postLabel(res.config), config: true },
    { label: "LLM", value: res.generation ? llmLabel(res.generation) : null, config: true },
    { label: "토큰", value: res.generation ? `${res.generation.input_tokens ?? 0} → ${res.generation.output_tokens ?? 0}` : null },
    { label: "인용 검증", value: res.validation?.status ? statusLabel(res.validation.status) : null },
    { label: "캐시", value: cacheSummaryText(res.cache) || (res.config ? "기록 없음" : null) },
    // 설정 해시: 위에 보이는 설정이 같은데 해시만 다를 때만 '그 밖의 설정'으로 알린다
    { label: "그 밖의 설정", value: run.pipeline_config_hash, hidden: true },
  ];
}

function renderCompareTable(a, b) {
  const fa = compareFields(a);
  const fb = compareFields(b);
  const same = (x, y) => String(x ?? "-") === String(y ?? "-");
  const visibleConfigDiffers = fa.some((f, i) => f.config && !same(f.value, fb[i].value));
  const rows = fa.map((f, i) => ({ f, g: fb[i] })).filter(({ f, g }) => {
    if (f.label === "인덱스") return manyIndexes() || !same(f.key, g.key);
    if (f.hidden) return !same(f.value, g.value) && !visibleConfigDiffers;
    return true;
  });
  const runHead = (run, slot) => h("th", { "data-tip": run?.run_id || "" },
    h("span", { class: `slot ${slot === "B" ? "b" : ""}`, text: slot }), run?.created_at ? fmtTime(run.created_at) : "-");
  const head = h("thead", {}, h("tr", {}, h("th", {}, h("span", { class: "sr-only", text: "항목" })), runHead(a.run, "A"), runHead(b.run, "B")));
  const body = h("tbody", {}, ...rows.map(({ f, g }) => {
    const differ = !same(f.label === "인덱스" ? f.key : f.value, f.label === "인덱스" ? g.key : g.value);
    const show = (x) => (f.hidden ? "다름" : (x.value ?? "-"));
    return h("tr", {},
      h("th", { text: f.label, "data-tip": f.hidden ? "표에 없는 설정도 다릅니다. Trace의 설정 스냅샷을 보세요." : null }),
      h("td", { class: differ ? "diff" : "", text: show(f), "data-tip": f.key || (f.hidden ? f.value : null) }),
      h("td", { class: differ ? "diff" : "", text: show(g), "data-tip": g.key || (g.hidden ? g.value : null) }));
  }));
  const cols = h("colgroup", {}, h("col", { class: "c-label" }), h("col"), h("col"));
  el("cmp-table").replaceChildren(cols, head, body);
}

/** 답변·검색·시간을 표와 같은 3열(항목 | A | B)로 놓아, 두 실행이 항상 같은 폭·같은 행 높이로 보이게 한다 */
function compareCell(slot, data, kind, totalMax, scoreMax) {
  const run = data.run || {};
  const res = data.result || {};
  const cls = slot === "B" ? "b" : "";
  if (kind === "answer") {
    const answer = run.error || res.final_answer || res.generation?.answer;
    const empty = run.status === "running" ? "실행 중이라 아직 결과가 없습니다." : (!res.generation && (res.retrieval || []).length ? "답변 생성을 끈 실행입니다 (검색만)." : "답변 없음");
    return h("pre", { class: `answer-box ${answer ? "" : "is-empty"}`, text: answer || empty });
  }
  if (kind === "hits") {
    const hits = (res.retrieval || []).slice(0, 5);
    return h("div", { class: "hbars" }, ...(hits.length ? hits.map((hh) => hbar({
      label: `#${hh.rank} p.${hh.pdf_page} ${hh.section_title || ""}`,
      value: Number(hh.score),
      max: scoreMax,
      text: Number(hh.score).toFixed(3),
      cls,
      tip: `${hh.section_title || ""}\n${hh.source_file} p.${hh.pdf_page}\n점수 ${Number(hh.score).toFixed(4)}`,
      wide: true,
    })) : [h("p", { class: "cmp-empty", text: "검색 결과 없음" })]));
  }
  const timings = h("div", { class: "waterfall" });
  renderWaterfall(timings, timingsToStages(res.stage_timings_ms, res.cache), { scaleTotal: totalMax, cls });
  return timings;
}

function renderCompareSections(a, b, totalMax, scoreMax) {
  const sections = [["answer", "답변"], ["hits", "검색 상위 5건"], ["timings", "단계별 시간"]];
  el("cmp-sections").replaceChildren(...sections.flatMap(([kind, label]) => [
    h("div", { class: "cmp-label", text: label, "data-tip": kind === "timings" ? "두 실행을 같은 시간 축으로 그립니다" : null }),
    h("div", { class: "cmp-cell a" }, h("h3", { class: "cmp-side-label", text: "실행 A" }),
      compareCell("A", a, kind, totalMax, scoreMax)),
    h("div", { class: "cmp-cell b" }, h("h3", { class: "cmp-side-label", text: "실행 B" }),
      compareCell("B", b, kind, totalMax, scoreMax)),
  ]));
}

export { loadCompareRuns, loadRunComparison, loadTraceList, refreshTraces, setupRunCombobox, swapCompareRuns, switchTraceTab };

export function handleTracesRefreshClick() {
  return whileLoading(viewEl("traces"), () => refreshTraces());
}

export function handleTraceFilterSubmit(e) { e.preventDefault(); reloadTraceList(); }

export function handleTraceMoreClick() {
  return withBusyButton(el("trace-more"), () => loadTraceList(true));
}

export function handleCmpSourceChange() {
  return loadCompareRuns().catch((err) => setStatus("cmp-status", err.message, "error"));
}

export function handleCmpRunBtnClick() {
  return whileLoading(el("trace-tab-compare"), loadRunComparison);
}

export function handleCmpSwapBtnClick() {
  swapCompareRuns();
  whileLoading(el("trace-tab-compare"), loadRunComparison);
}

function reloadTraceList() {
  return whileLoading(el("trace-list").closest(".list-pane"), async () => {
    state.selectedTraceId = null;
    setRouteParams({ trace: null });
    await loadTraceList(false);
  });
}

export { reloadTraceList };
