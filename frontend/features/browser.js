import { initLab } from "./data.js";
import { initPlayground, invalidateOpenAIModels, loadOpenAIModels, updateOpenAINotes } from "./playground.js";
import { opLabel } from "./pipeline.js";
import { pollJobs, provenanceLine, refreshHome, restorePrefs } from "./overview.js";
import { positionComparisonSettingOptions, refreshExperiments } from "./experiments.js";
import { refreshArtifacts } from "./artifacts.js";
import { refreshTraces, setupRunCombobox } from "./trace.js";

"use strict";

/* ============================================================================
 * Brother RAG Research Lab — Web Frontend (FastAPI /api 연동)
 * - 모든 사용자 입력 및 API 응답은 textContent / DOM API로만 렌더링
 * - X-OpenAI-Api-Key: sessionStorage 탭 단위 저장, 모델 조회·질의·임베딩·검색에 사용
 * ========================================================================== */

const el = (id) => document.getElementById(id);
/** 화면 영역. id를 주소의 #화면이름과 다르게 두어, 브라우저가 Tab 시작점을 본문으로 옮기지 않게 한다 */
const viewEl = (name) => document.getElementById(`view-${name}`);
const PAGE_SIZE = 50;
const LAB_VIEWS = ["pdf", "chunking", "embedding", "retrieval"];
const VIEWS = ["home", "rag-work", "playground", "traces", "experiments", "artifacts", ...LAB_VIEWS];
const compactLayout = matchMedia("(max-width: 900px)");

sessionStorage.removeItem("rag-team-credential");
let openaiApiKey = sessionStorage.getItem("rag-openai-api-key") || "";
let sessionState = { authentication_required: false };

const state = {
  goldPages: [],
  homeRequest: 0,
  defaultConfig: null,
  indexes: [],
  documents: [],
  runs: [],
  traces: [],
  experiments: [],
  lastQueryResult: null,
  selectedTraceId: null,
  selectedStages: [],
  selectedExpId: null,
  artifact: { page: 0, path: null, listReq: 0, detailReq: 0 },
};

/* ---------------- Utilities ---------------- */
function setStatus(id, message = "", mode = "") {
  const node = el(id);
  if (!node) return;
  node.textContent = message;
  node.classList.toggle("error", mode === "error");
  node.classList.toggle("loading", mode === "loading");
}

/**
 * 작업이 끝날 때까지 node의 내용을 숨기고 스피너를 보여 준다.
 * 내용은 다 준비된 뒤 한 번에 나타난다. 같은 node에 겹쳐 호출돼도 마지막 작업이 끝날 때 풀린다.
 */
async function whileLoading(node, task) {
  if (!node) return task();
  node.loadingCount = (node.loadingCount || 0) + 1;
  node.classList.add("is-loading");
  node.setAttribute("aria-busy", "true");
  try {
    return await task();
  } finally {
    node.loadingCount -= 1;
    if (node.loadingCount <= 0) {
      node.loadingCount = 0;
      node.classList.remove("is-loading");
      node.removeAttribute("aria-busy");
    }
  }
}

/** 작은 버튼 작업: 끝날 때까지 버튼을 잠가 두 번 누르지 않게 한다 */
async function withBusyButton(btn, task, statusId = "trace-list-status") {
  btn.disabled = true;
  btn.setAttribute("aria-busy", "true");
  try {
    return await task();
  } catch (err) {
    setStatus(statusId, err.message, "error");
    return undefined;
  } finally {
    btn.disabled = false;
    btn.removeAttribute("aria-busy");
  }
}

/** 이미지가 실제로 그려질 준비가 될 때까지 기다린다 */
function setImage(img, src) {
  if (!src) {
    img.removeAttribute("src");
    return Promise.resolve();
  }
  if (img.getAttribute("src") !== src) img.src = src;
  return img.decode ? img.decode().catch(() => {}) : Promise.resolve();
}

/** 쿼리 문자열. 값이 없는(undefined·null) 항목은 보내지 않는다 */
function qs(params) {
  const clean = Object.entries(params).filter(([, v]) => v !== undefined && v !== null);
  return new URLSearchParams(clean).toString();
}

async function apiRequest(path, { method = "GET", body, binary = false, sendOpenAI = false, withTotal = false, signal,
  keepalive = false } = {}) {
  const headers = new Headers();
  if (sendOpenAI && openaiApiKey) {
    headers.set("X-OpenAI-Api-Key", openaiApiKey);
  }
  if (body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  const requestBody = body === undefined ? undefined : JSON.stringify(body);
  const response = await fetch(`/api${path}`, {
    method,
    headers,
    body: requestBody,
    cache: "no-store",
    signal,
    keepalive: keepalive && (!requestBody || new Blob([requestBody]).size <= 64_000),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = payload?.detail;
    const msg = Array.isArray(detail)
      ? detail.map((f) => (f.loc ? `${f.loc.join(".")}: ${f.msg}` : f.msg)).join(" · ")
      : (typeof detail === "string" ? detail : "");
    if (response.status === 401 && sessionState.google_enabled) {
      sessionState.google_user = null;
      window.dispatchEvent(new Event("session-expired"));
      syncAuthUI();
      showAccessPanel();
    }
    const err = new Error(msg || `요청에 실패했습니다 (HTTP ${response.status}).`);
    err.status = response.status;
    throw err;
  }
  if (binary) return response.blob();
  if (withTotal) {
    const data = await response.json();
    const total = Number(response.headers.get("X-Total-Count"));
    return { data, total: Number.isFinite(total) ? total : data.length };
  }
  return response.json();
}

function sizeLabel(bytes) {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function fmtMs(ms) {
  if (ms === null || ms === undefined || Number.isNaN(Number(ms))) return "-";
  return `${Math.round(Number(ms)).toLocaleString("ko")} ms`;
}

function fmtShort(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n)) return "-";
  if (n < 1000) return `${Math.round(n)}ms`;
  return `${(n / 1000).toFixed(n < 10000 ? 1 : 0)}s`;
}

function fmtTime(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso || "";
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function fmtRatio(v) {
  return v === null || v === undefined || Number.isNaN(Number(v)) ? "-" : Number(v).toFixed(3);
}

/* ---------------- 사람이 읽는 이름 ----------------
 * 내부 코드와 ID는 화면에 그대로 쓰지 않고, 필요하면 툴팁(data-tip)으로만 보여 준다. */
const STAGE_LABELS = {
  rag_pipeline: "전체",
  query_processing: "질문 처리",
  query_embedding: "질문 임베딩",
  dense_retrieval: "벡터 검색",
  bm25_retrieval: "BM25 검색",
  rrf_fusion: "결과 합치기",
  result_fusion: "결과 합치기",
  workbench_step: "단계별 작업 실행",
  reranking: "재정렬",
  context_assembly: "문맥 구성",
  prompt_construction: "프롬프트 작성",
  llm_generation: "답변 생성",
  citation_validation: "인용 검증",
  build_index: "인덱스 빌드",
  pdf_parsing: "PDF 파싱",
  chunking: "청킹",
  embedding: "임베딩",
  vector_indexing: "벡터 색인",
  index_text: "색인 텍스트",
  weighted_fusion: "점수 가중합",
  expand_parent: "부모로 확장",
  expand_section: "섹션으로 확장",
  expand_neighbors: "이웃으로 확장",
  mmr: "다양성 재정렬",
  limit: "상위 N개",
  min_score: "점수 하한",
};
const STATUS_LABELS = {
  ok: "정상", error: "오류", running: "실행 중", done: "완료", failed: "실패", queued: "대기",
  created: "생성됨", ready: "준비됨", building: "빌드 중",
  cancelled: "취소됨",
  valid: "인용 정상", no_citation: "인용 없음", invalid_citation: "잘못된 인용", insufficient_evidence: "근거 부족",
};
const METHOD_LABELS = { dense: "벡터", bm25: "BM25", hybrid: "하이브리드", rrf: "하이브리드" };
const JOB_KIND_LABELS = { run_experiment: "실험 실행", build_index: "인덱스 빌드" };
const TRACE_TYPE_LABELS = { online: "질의", offline: "인덱스 빌드" };
const FIELD_LABELS = {
  "retrieval.method": "검색 방식", "retrieval.top_k": "검색 Top-K", "retrieval.use_model_filter": "모델명 필터",
  "rerank.enabled": "재정렬", "rerank.model": "재정렬 모델", "rerank.top_n": "재정렬 개수",
  "context.top_k": "문맥 Top-K", "generation.provider": "LLM 공급자", "generation.model": "LLM 모델",
  "generation.mode": "생성 모드", "generation.temperature": "temperature",
  "chunk.method": "청킹 방식", "chunk.chunk_size": "청크 크기", "chunk.chunk_overlap": "청크 겹침",
  "embed.provider": "임베딩 공급자", "embed.model": "임베딩 모델",
};

/** 'coarse/dense_retrieval:toc' → 'coarse · 벡터 검색 (toc)', 'reranking#2' → '재정렬 2' */
function stageLabel(code) {
  if (!code) return "";
  if (STAGE_LABELS[code]) return STAGE_LABELS[code];
  const [prefix, rest] = code.includes("/") ? code.split(/\/(.*)/s) : [null, code];
  const [baseRep, nth] = rest.split("#");
  const [base, sub] = baseRep.split(":");
  const label = `${STAGE_LABELS[base] || (typeof opLabel === "function" ? opLabel("post", base) : base)}${sub ? ` (${sub})` : ""}${nth ? ` ${nth}` : ""}`;
  return prefix ? `${prefix} · ${label}` : label;
}
/** 단계 이름 → 종류 (화면이 내용을 어떻게 보여 줄지): 'fine/dense_retrieval:chunk' → 'dense_retrieval' */
const stageKind = (code) => (code || "").split("/").pop().split(/[:#]/)[0];
const statusLabel = (code) => STATUS_LABELS[code] || code;
const methodLabel = (code) => METHOD_LABELS[code] || code;

function shortModel(name) {
  return String(name || "").split("/").pop();
}

/** 검색 단계 요약: 'coarse: dense → fine: dense+bm25 rrf' (예전 설정은 검색 방식 이름) */
function retrievalLabel(cfg) {
  if (!cfg?.retrieval) return null;
  if (!Array.isArray(cfg.retrieval)) return methodLabel(cfg.retrieval.method);
  const many = cfg.retrieval.length > 1;
  return cfg.retrieval.map((st) => `${many ? `${st.name}: ` : ""}${st.retrievers.map((r) => methodLabel(r.op)).join("+")}${st.fuse ? ` (${st.fuse.op})` : ""}`).join(" → ");
}

function postLabel(cfg) {
  if (!cfg) return null;
  if (!Array.isArray(cfg.post)) return cfg.rerank?.enabled === undefined ? null : (cfg.rerank.enabled ? "재정렬" : "없음");
  return cfg.post.length ? cfg.post.map((s) => stageLabel(s.op === "rerank" ? "reranking" : s.op)).join(" → ") : "없음";
}

function llmLabel(gen) {
  if (!gen) return "-";
  if (gen.provider === "mock") return "Mock";
  return gen.model || gen.provider;
}

/** idx_… 대신 '청킹 방식 크기/겹침 · 임베딩 모델' (계층형이면 '계층 parent⊃child 400/80 · 모델 · 인덱스 2개') */
function indexLabel(version) {
  if (!version) return "-";
  const idx = state.indexes.find((i) => i.index_version === version);
  if (!idx) return version;
  const c = idx.chunk_config || {};
  const e = idx.embed_config || {};
  if (c.chunking && idx.pipeline) {
    const levels = idx.pipeline.chunking.levels;
    const last = levels[levels.length - 1].steps.slice(-1)[0]?.params || {};
    const emb = idx.pipeline.indexes.find((ix) => ix.embedder)?.embedder;
    const base = [`${levels.length > 1 ? `계층 ${levels.map((l) => l.name).join("⊃")}` : levels[0].steps.map((s) => s.op).join("+")}`
      + `${last.size ? ` ${last.size}${last.overlap ? `/${last.overlap}` : ""}` : ""}`,
    emb ? shortModel(emb.params?.model || emb.op) : "BM25 전용",
    idx.pipeline.indexes.length > 1 ? `인덱스 ${idx.pipeline.indexes.length}개` : null].filter(Boolean).join(" · ");
    const twins = state.indexes.filter((i) => i !== idx && i.chunk_config?.chunking && JSON.stringify(i.pipeline) === JSON.stringify(idx.pipeline));
    return twins.length ? `${base} (${fmtTime(idx.created_at)})` : base;
  }
  const base = `${c.method ?? "?"} ${c.chunk_size ?? "?"}/${c.chunk_overlap ?? "?"} · ${shortModel(e.model || e.provider)}`;
  const twins = state.indexes.filter((i) => i !== idx && i.chunk_config?.method === c.method
    && i.chunk_config?.chunk_size === c.chunk_size && i.chunk_config?.chunk_overlap === c.chunk_overlap
    && i.embed_config?.model === e.model);
  return twins.length ? `${base} (${fmtTime(idx.created_at)})` : base;
}

/** 인덱스가 하나뿐이면 굳이 보여 줄 필요가 없다 */
const manyIndexes = () => state.indexes.length > 1;

async function ensureIndexes() {
  if (!state.indexes.length) state.indexes = await apiRequest("/indexes").catch(() => []);
}

function formatValue(v) {
  if (typeof v === "boolean") return v ? "켬" : "끔";
  if (v === null || v === undefined || v === "") return "없음";
  return typeof v === "string" && v.includes("/") ? shortModel(v) : String(v);
}

/** changed_fields {"retrieval.method": ["dense", "bm25"]} → ["검색 방식: dense → bm25"] */
function changedFieldLines(changed) {
  let obj = changed;
  if (typeof obj === "string") {
    try { obj = JSON.parse(obj); } catch { return []; }
  }
  if (!obj || typeof obj !== "object") return [];
  return Object.entries(obj).map(([field, pair]) => {
    const [from, to] = Array.isArray(pair) ? pair : [undefined, pair];
    const label = FIELD_LABELS[field] || fieldPathLabel(field);
    const fmt = field.endsWith(".method") ? (v) => methodLabel(v)
      : (v) => (Array.isArray(v) ? (v.length ? v.join(" → ") : "없음") : formatValue(v));
    return `${label}: ${fmt(from)} → ${fmt(to)}`;
  });
}

const PATH_WORDS = {
  parse: "파싱", chunking: "청킹", indexes: "인덱스", query: "질문 처리", retrieval: "검색", post: "후처리",
  context: "문맥", prompt: "프롬프트", generation: "답변 생성", validation: "검증", retrievers: "검색기", fuse: "융합",
  represent: "색인 텍스트", embedder: "임베딩", top_k: "Top-K", scope: "범위", use_model_filter: "모델명 필터",
  mode: "생성 모드", within: "자를 범위", level: "계층", skip_front_matter: "표지·목차 빼기", size: "크기", overlap: "겹침",
  model: "모델", op: "연산자",
};
/** v2 설정 경로 'retrieval.fine.retrievers.0:dense.params.top_k' → '검색 fine · dense · Top-K' */
function fieldPathLabel(path) {
  return path.split(".").filter((seg) => !["levels", "steps", "params"].includes(seg))
    .map((seg) => (seg.includes(":") ? seg.split(":")[1] : (PATH_WORDS[seg] || seg))).join(" · ");
}

/* ---------------- DOM / SVG 빌더 ---------------- */
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) node.append(c);
  return node;
}

const SVGNS = "http://www.w3.org/2000/svg";
function sv(tag, attrs = {}, text = null) {
  const node = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) node.setAttribute(k, String(v));
  if (text !== null) node.textContent = text;
  return node;
}

/* ---------------- 툴팁 (data-tip) ---------------- */
const tooltip = h("div", { class: "tooltip", role: "tooltip", hidden: true });
document.body.append(tooltip);

function placeTooltip(x, y) {
  const w = tooltip.offsetWidth;
  const ht = tooltip.offsetHeight;
  tooltip.style.left = `${Math.max(8, Math.min(x + 12, innerWidth - w - 8))}px`;
  tooltip.style.top = `${y + ht + 24 > innerHeight ? y - ht - 10 : y + 16}px`;
}

document.addEventListener("pointerover", (e) => {
  const t = e.target.closest?.("[data-tip]");
  if (!t) { tooltip.hidden = true; return; }
  tooltip.textContent = t.getAttribute("data-tip");
  tooltip.hidden = false;
  placeTooltip(e.clientX, e.clientY);
});
document.addEventListener("pointermove", (e) => {
  if (!tooltip.hidden) placeTooltip(e.clientX, e.clientY);
});
document.addEventListener("focusin", (e) => {
  const t = e.target.closest?.("[data-tip]");
  if (!t) { tooltip.hidden = true; return; }
  const r = t.getBoundingClientRect();
  tooltip.textContent = t.getAttribute("data-tip");
  tooltip.hidden = false;
  placeTooltip(r.left, r.bottom - 8);
});
document.addEventListener("focusout", () => { tooltip.hidden = true; });
window.addEventListener("scroll", () => { tooltip.hidden = true; }, { passive: true });

/* ---------------- 차트 ---------------- */
const chartRedraws = new Map();
const chartObserver = new ResizeObserver((entries) => {
  for (const entry of entries) chartRedraws.get(entry.target)?.();
});

function mountChart(container, draw) {
  let lastWidth = -1;
  const run = () => {
    const w = container.clientWidth;
    if (!w || w === lastWidth) return;
    lastWidth = w;
    draw(w);
  };
  chartRedraws.set(container, run);
  chartObserver.observe(container);
  run();
}

function niceScale(max, count = 4) {
  if (!(max > 0)) return { top: 1, step: 0.25 };
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((st) => st >= raw);
  return { top: Math.ceil(max / step) * step, step };
}

/** 세로 막대 그래프. items: [{ value, err, tip, onClick }] */
function columnChart(container, items, { label = "", fmt = fmtShort, height = 150 } = {}) {
  if (!items.length) {
    container.replaceChildren(h("div", { class: "chart-empty", text: "표시할 데이터가 없습니다." }));
    return;
  }
  mountChart(container, (w) => {
    const padL = 44, padT = 14, padB = 6;
    const base = height - padB;
    const { top, step } = niceScale(Math.max(...items.map((i) => Number(i.value) || 0)));
    const y = (v) => padT + (base - padT) * (1 - v / top);
    const slot = (w - padL) / items.length;
    const bw = Math.max(3, Math.min(24, slot * 0.62));
    const svg = sv("svg", { width: w, height, role: "group", "aria-label": `${label}${items.some((it) => it.onClick) ? " (화살표 키로 막대 이동, Enter로 열기)" : ""}` });

    for (let t = 0; t <= top + step / 2; t += step) {
      svg.append(
        sv("line", { class: t === 0 ? "axis" : "grid", x1: padL, x2: w, y1: y(t), y2: y(t) }),
        sv("text", { class: "tick", x: padL - 8, y: y(t) + 3.5, "text-anchor": "end" }, fmt(t)),
      );
    }
    items.forEach((it, i) => {
      const v = Math.max(0, Number(it.value) || 0);
      const x = padL + slot * i + (slot - bw) / 2;
      const yv = Math.min(y(v), base - 1);
      const r = Math.min(4, bw / 2, base - yv);
      const tipText = it.tip || fmt(v);
      const g = sv("g", {
        class: "col", tabindex: it.onClick ? (i === items.length - 1 ? 0 : -1) : null,
        role: it.onClick ? "button" : null, "aria-label": it.onClick ? tipText.replace(/\n/g, ", ") : null, "data-tip": tipText,
      });
      g.append(
        sv("rect", { class: "hit", x: padL + slot * i, y: padT, width: slot, height: base - padT }),
        sv("path", {
          class: `bar ${it.err ? "err" : ""}`,
          d: `M${x},${base} V${yv + r} Q${x},${yv} ${x + r},${yv} H${x + bw - r} Q${x + bw},${yv} ${x + bw},${yv + r} V${base} Z`,
        }),
      );
      if (it.err) g.append(sv("text", { class: "tick", x: x + bw / 2, y: yv - 4, "text-anchor": "middle", fill: "var(--crit-text)" }, "×"));
      if (it.onClick) {
        g.addEventListener("click", it.onClick);
        g.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); it.onClick(); return; }
          // 막대 사이는 화살표 키로 이동(그래프 전체가 Tab 정지점 하나)
          const bars = [...svg.querySelectorAll("g.col[role=button]")];
          const at = bars.indexOf(g);
          const next = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: bars.length - 1 }[e.key];
          if (next === undefined || !bars[next]) return;
          e.preventDefault();
          for (const b of bars) b.setAttribute("tabindex", "-1");
          bars[next].setAttribute("tabindex", "0");
          bars[next].focus();
        });
      }
      svg.append(g);
    });
    container.replaceChildren(svg);
  });
}

/** 가로 막대 한 줄: 이름 | 막대 | 값 */
function hbar({ label, value, max, text, tip, cls = "", wide = false, onClick = null }) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (Number(value) || 0) / max * 100)) : 0;
  const row = h(onClick ? "button" : "div", {
    class: `hbar ${wide ? "wide-label" : ""}`, type: onClick ? "button" : null,
    "data-tip": tip || `${label}: ${text ?? value}`, onclick: onClick,
  },
  h("span", { class: "lbl", text: label }),
  h("span", { class: "track" }, h("span", { class: `fill ${cls}`, style: `width:${pct}%` })),
  h("span", { class: "val", text: text ?? String(value) }));
  if (onClick) row.style.cssText = "background:none;border:0;text-align:left;cursor:pointer;width:calc(100% + 8px)";
  return row;
}

/** A/B 두 값을 한 줄에 겹쳐 그리는 막대 */
function pairBar({ label, a, b, max, fmt = fmtRatio, tip, extra = null, wide = false, onClick = null }) {
  const pct = (v) => (max > 0 && v !== null && v !== undefined ? Math.max(0, Math.min(100, Number(v) / max * 100)) : 0);
  const row = h(onClick ? "button" : "div", {
    class: `hbar ${wide ? "wide-label" : ""}`, type: onClick ? "button" : null, onclick: onClick,
    "data-tip": tip || `${label}\nA ${fmt(a)}  ·  B ${fmt(b)}`,
  },
  h("span", { class: "lbl", text: label }),
  h("span", { class: "track pair" },
    h("span", { class: "fill", style: `width:${pct(a)}%` }),
    h("span", { class: "fill b", style: `width:${pct(b)}%` })),
  h("span", { class: "val pair" }, h("span", { text: fmt(a) }), extra || h("span", { class: "faint", text: fmt(b) })));
  if (onClick) row.style.cssText = "background:none;border:0;text-align:left;cursor:pointer;width:calc(100% + 8px)";
  return row;
}

/** 단계 워터폴. stages: [{ label, ms, err, tip }] */
function renderWaterfall(container, stages, { onSelect = null, selected = 0, scaleTotal = null, cls = "", collapseAfter = 0 } = {}) {
  if (!stages.length) {
    container.replaceChildren(h("div", { class: "chart-empty", text: "단계 기록이 없습니다." }));
    return;
  }
  // 시작 시각이 모두 있으면 실제 위치에, 없으면 순서대로 이어 붙인다.
  const timed = stages.every((st) => Number.isFinite(st.start));
  let cursor = 0;
  const spans = stages.map((st) => {
    const ms = Number(st.ms) || 0;
    const start = timed ? st.start : cursor;
    cursor += ms;
    return { start, ms };
  });
  const total = Math.max(scaleTotal || 0, ...spans.map((sp) => sp.start + sp.ms));
  const rows = stages.map((st, idx) => {
    const { start, ms } = spans[idx];
    const left = total > 0 ? start / total * 100 : 0;
    const width = total > 0 ? Math.max(0.6, ms / total * 100) : 0.6;
    const row = h(onSelect ? "button" : "div", {
      class: `wf-row ${st.err ? "err" : ""}`, type: onSelect ? "button" : null, role: onSelect ? null : "listitem",
      "aria-current": onSelect && idx === selected ? "true" : null,
      "data-tip": st.tip || `${st.label}\n${fmtMs(ms)} (${total ? Math.round(ms / total * 100) : 0}%)`,
    },
    h("span", { class: "lbl", style: st.depth ? `padding-left:${st.depth * 12}px` : null },
      `${st.err ? "× " : ""}${st.label}`, st.cache ? h("span", { class: "cache-badge", text: "캐시" }) : null),
    h("span", { class: "track" }, h("span", { class: `fill ${cls} ${st.depth === 0 && stages.length > 1 && timed ? "parent" : ""}`, style: `left:${Math.min(left, 99.4)}%;width:${Math.min(width, 100 - Math.min(left, 99.4))}%` })),
    h("span", { class: "val", text: fmtShort(ms) }));
    if (onSelect) {
      row.addEventListener("click", () => {
        for (const r of container.querySelectorAll(".wf-row")) r.removeAttribute("aria-current");
        row.setAttribute("aria-current", "true");
        onSelect(idx);
      });
    }
    return row;
  });
  const axis = h("div", { class: "wf-axis", "aria-hidden": "true" },
    h("span"), h("span", {}, h("span", { text: "0" }), h("span", { text: fmtShort(total / 2) }), h("span", { text: fmtShort(total) })), h("span"));
  if (onSelect) container.removeAttribute("role"); else container.setAttribute("role", "list");
  // 단계가 많으면 앞부분만 보여 주고 나머지는 펼쳐 보게 한다
  const parts = [...rows];
  container.expandAll = () => {};
  if (collapseAfter && rows.length > collapseAfter + 3) {
    const hidden = rows.slice(collapseAfter);
    for (const r of hidden) r.hidden = true;
    const toggle = h("button", { type: "button", class: "btn btn-quiet btn-sm wf-more", text: `나머지 ${hidden.length}개 단계 보기` });
    container.expandAll = () => {
      for (const r of hidden) r.hidden = false;
      toggle.remove();
    };
    toggle.addEventListener("click", () => container.expandAll());
    parts.push(toggle);
  }
  container.replaceChildren(...parts, axis);
}

/** stage_timings_ms → 워터폴 입력. rag_pipeline 같은 전체 구간은 맨 위 상위 막대로 둔다. */
function timingsToStages(timings, cacheMap = {}) {
  const entries = Object.entries(timings || {}).map(([code, ms]) => {
    const c = cacheMap?.[code];
    return {
      code, label: stageLabel(code), ms: Number(ms) || 0, cache: c?.hit === true,
      tip: `${stageLabel(code)} (${code})\n${fmtMs(ms)}${c?.hit ? `\n캐시 적중 · 약 ${fmtShort(c.saved_ms || 0)} 절약` : (c && c.hit === false ? "\n캐시 미적중" : "")}`,
    };
  });
  const childSum = (skip) => entries.filter((e) => e !== skip).reduce((sum, e) => sum + e.ms, 0);
  const parent = entries.find((e) => e.code === "rag_pipeline")
    || entries.find((e) => entries.length > 2 && e.ms >= childSum(e) * 0.95);
  if (!parent) return entries;
  let cursor = 0;
  const children = entries.filter((e) => e !== parent).map((e) => {
    const st = { ...e, start: cursor, depth: 1 };
    cursor += e.ms;
    return st;
  });
  return [{ ...parent, start: 0, depth: 0 }, ...children];
}

/** 1~10위 중 첫 정답 위치 */
function rankStrip(rank) {
  const strip = h("span", { class: "rank-strip", "aria-hidden": "true" });
  for (let i = 1; i <= 10; i += 1) {
    const cls = rank === null || rank === undefined || rank > 10 ? "miss" : (i === rank ? "hit" : "");
    strip.append(h("i", { class: cls }));
  }
  return h("span", { class: "rank-cell", "data-tip": rank ? `첫 정답 ${rank}위` : "10위 안에 정답 없음" },
    strip, h("span", { class: "mono", text: rank ? `#${rank}` : "–" }));
}

function statusCls(status) {
  if (["ok", "done", "valid", "ready", "success"].includes(status)) return "tag-ok";
  if (["error", "failed", "invalid_citation", "invalid"].includes(status)) return "tag-err";
  return "tag-warn";
}

/** 목록 한 줄 */
function makeRow({ rank = null, title, href = null, status = null, statusClass = null, meta = null, body = null, bar = null, aside = null, tip = null, extra = null }, tail = null) {
  const head = h("div", { class: "row-head" },
    href ? h("a", { class: "row-title", href, text: title, "data-tip": tip || title }) : h("span", { class: "row-title", text: title, "data-tip": tip || title }),
    status ? makeTag(statusLabel(status), statusClass || statusCls(status)) : aside);
  const main = h("div", { class: "row-main" }, head);
  if (meta) main.append(h("div", { class: "row-meta", text: meta }));
  if (extra) main.append(extra);
  if (bar) main.append(h("span", { class: "track", "data-tip": bar.tip || "" }, h("span", { class: `fill ${bar.cls || ""}`, style: `width:${Math.max(0, Math.min(100, bar.pct))}%` })));
  if (body) {
    const p = h("p", { class: "row-body", text: body, tabindex: 0, title: "눌러서 펼치기/접기" });
    const toggle = () => p.classList.toggle("open");
    p.addEventListener("click", toggle);
    p.addEventListener("keydown", (e) => { if (e.key === "Enter") toggle(); });
    main.append(p);
  }
  if (tail) main.append(tail);
  return h("li", { class: `row ${rank === null ? "no-rank" : ""}` },
    rank === null ? null : h("span", { class: "row-rank", text: String(rank) }), main);
}

function hitRow(hit, maxScore, showMethod = false, indexVersion = null) {
  return makeRow({
    extra: provenanceLine(hit, indexVersion),
    rank: hit.rank,
    title: hit.section_title || `p.${hit.pdf_page}`,
    tip: `${hit.section_title || ""}\n${hit.chunk_id}`,
    aside: h("span", { class: "mono small", text: Number(hit.score).toFixed(4) }),
    meta: `${hit.source_file} · p.${hit.pdf_page}${showMethod ? ` · ${methodLabel(hit.retrieval_method)}` : ""}`,
    bar: { pct: maxScore > 0 ? Number(hit.score) / maxScore * 100 : 0, tip: `점수 ${Number(hit.score).toFixed(4)} (1위 대비 ${maxScore > 0 ? Math.round(Number(hit.score) / maxScore * 100) : 0}%)` },
    body: hit.text,
  });
}

/** 한 결과 안에서 검색 방식이 섞여 있을 때만 행마다 방식을 보여 준다 */
const mixedMethods = (hits) => new Set(hits.map((hh) => hh.retrieval_method)).size > 1;

function makeKvRow(label, value) {
  const row = document.createElement("div");
  row.className = "kv-row";
  const k = document.createElement("span");
  k.textContent = label;
  const v = document.createElement("span");
  v.textContent = value === null || value === undefined ? "-" : String(value);
  row.append(k, v);
  return row;
}

function makeTag(text, cls = "") {
  const span = document.createElement("span");
  span.className = `tag ${cls}`.trim();
  span.textContent = text;
  return span;
}

function renderSelectableList(listId, items, currentKey, onSelect) {
  el(listId).replaceChildren(...items.map(({ key, label, meta, bar, error }) => {
    const btn = h("button", { type: "button", "data-key": key, class: error ? "has-error" : null, text: label });
    if (key === currentKey) btn.setAttribute("aria-current", "true");
    if (meta) btn.append(h("small", { text: meta }));
    if (bar) {
      btn.append(h("span", { class: "mini", "data-tip": bar.tip || "" },
        h("span", { class: "track" }, h("span", { class: "fill", style: `width:${Math.max(0, Math.min(100, bar.pct))}%` })),
        h("span", { text: bar.text })));
    }
    btn.addEventListener("click", () => onSelect(key));
    return h("li", {}, btn);
  }));
}

function markListSelected(listId, key) {
  for (const btn of el(listId).querySelectorAll("button")) {
    if (btn.dataset.key === key) btn.setAttribute("aria-current", "true");
    else btn.removeAttribute("aria-current");
  }
}

/* ---------------- 모달 (<dialog>) ---------------- */
function openModal(id, focusId = null) {
  const dialog = el(id);
  if (!dialog.open) dialog.showModal();
  if (focusId) el(focusId).focus();
}

function closeModal(id) {
  const dialog = el(id);
  if (dialog.open) dialog.close();
}

function confirmDialog(title, message, okLabel = "확인") {
  const dialog = el("confirm-dialog");
  el("confirm-title").textContent = title;
  el("confirm-message").textContent = message;
  const okBtn = el("confirm-ok");
  okBtn.textContent = okLabel;
  return new Promise((resolve) => {
    let settled = false;
    const finish = (accepted) => {
      if (settled) return;
      settled = true;
      okBtn.removeEventListener("click", onOk);
      dialog.removeEventListener("close", onClose);
      resolve(accepted);
    };
    const onOk = () => {
      finish(true);
      dialog.close();
    };
    const onClose = () => finish(false);
    okBtn.addEventListener("click", onOk);
    dialog.addEventListener("close", onClose);
    openModal("confirm-dialog", "confirm-cancel");
  });
}

const THEME_KEY = "rag-lab-theme";
function applyTheme(theme) {
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
  const sel = el("theme-select");
  if (sel) sel.value = theme === "light" || theme === "dark" ? theme : "system";
}

function initTheme() {
  try {
    applyTheme(localStorage.getItem(THEME_KEY) || "system");
  } catch {
    applyTheme("system");
  }
}

function hasServerOpenAI() {
  return Boolean(sessionState.server_openai);
}

function showAccessPanel() {
  const focus = sessionState.google_enabled ? (sessionState.google_user ? "google-logout" : "google-login") : "openai-key";
  openModal("access", focus);
  if (!sessionState.google_enabled || sessionState.google_user) loadOpenAIModels();
}

function syncAuthUI() {
  const googleUser = sessionState.google_user;
  el("google-auth-card").hidden = !sessionState.google_enabled;
  el("google-login").hidden = Boolean(googleUser);
  el("google-logout").hidden = !googleUser;
  if (googleUser) setStatus("google-auth-status", googleUser);
  for (const field of document.querySelectorAll("[data-owner-field]")) field.hidden = Boolean(googleUser);
  const pill = el("auth-pill");
  pill.hidden = !sessionState.authentication_required;
  const dot = el("auth-dot");
  dot.classList.toggle("ready", Boolean(googleUser));
  dot.classList.toggle("warn", !googleUser);
  const label = googleUser ? "Google 로그인 연결됨" : "Google 로그인 필요";
  el("auth-pill-text").textContent = label;
  pill.setAttribute("aria-label", label);
  pill.setAttribute("data-tip", label);
}

function syncOpenAIUI() {
  const hasKey = Boolean(openaiApiKey);
  const hasServer = hasServerOpenAI();
  const ready = hasKey || hasServer;
  const label = hasKey ? "OpenAI 키 있음 (이 탭)" : hasServer ? "OpenAI 서버 키 사용" : "OpenAI 키 없음";
  el("openai-dot").classList.toggle("ready", ready);
  el("openai-pill-text").textContent = label;
  const pill = el("openai-pill");
  pill.setAttribute("aria-label", label);
  pill.setAttribute("data-tip", label);
  if (el("pg-openai-note")) updateOpenAINotes();
}

/* ---------------- Routing ---------------- */
function parseHash() {
  const raw = location.hash.replace(/^#/, "");
  const [viewPart, queryPart] = raw.split("?");
  const fallbackView = location.pathname.replace(/\/+$/, "").toLowerCase() === "/artifacts" ? "artifacts" : "home";
  const params = new URLSearchParams(queryPart || "");
  if (viewPart === "lab") {
    const tab = params.get("tab");
    const view = !params.has("doc") && LAB_VIEWS.includes(tab) ? tab : "pdf";
    params.delete("tab");
    return { view, params };
  }
  const view = VIEWS.includes(viewPart) ? viewPart : fallbackView;
  return { view, params };
}

/** 지금 화면의 선택 상태를 주소에 남긴다(새로고침·링크 공유용). 화면을 다시 불러오지는 않는다 */
function setRouteParams(updates) {
  const { view, params } = parseHash();
  for (const [k, v] of Object.entries(updates)) {
    if (v === null || v === undefined || v === "" || v === false) params.delete(k);
    else params.set(k, String(v));
  }
  const q = params.toString();
  history.replaceState(null, "", `#${view}${q ? `?${q}` : ""}`);
}

function navigate(view, params = null) {
  const suffix = params ? `?${qs(params)}` : "";
  location.hash = `#${view}${suffix}`;
}

function revealCompactDetail(headingId) {
  if (!compactLayout.matches) return;
  const heading = el(headingId);
  const detail = heading.closest(".stage-detail, .detail-pane");
  if (!detail?.getClientRects().length) return;
  detail.scrollIntoView({ block: "start" });
  heading.focus({ preventScroll: true });
}

function loadBrowserRoute(view, params) {
  if (location.hash === "#lab" || location.hash.startsWith("#lab?")) setRouteParams({});
  const load = (task) => whileLoading(viewEl(view), task);
  if (view === "home") load(refreshHome);
  else if (view === "playground") load(() => initPlayground());
  else if (LAB_VIEWS.includes(view)) load(() => initLab(view, params));
  else if (view === "traces") load(() => refreshTraces(params.get("trace")));
  else if (view === "experiments") load(refreshExperiments);
  else if (view === "artifacts") {
    const deepPath = params.get("path");
    if (deepPath) {
      const cat = deepPath.split("/")[0];
      if (["runs", "experiments", "traces", "indexes", "parsed"].includes(cat)) {
        el("category").value = cat;
      }
      state.artifact.path = deepPath;
      state.artifact.page = 0;
      state.artifact.row = Math.max(1, Number(params.get("row")) || 1);
    }
    load(() => refreshArtifacts(deepPath)).then(() => {
      if (deepPath) revealCompactDetail("artifact-title");
    });
  }
}

/* ============================================================================
 * EVENT BINDINGS & INIT
 * ========================================================================== */
function connectBrowserWidgets() {
  const syncCompactPanels = () => {
    el("pg-settings-panel").open = !compactLayout.matches;
    el("pdf-toc-panel").open = !compactLayout.matches;
  };
  syncCompactPanels();
  compactLayout.addEventListener("change", syncCompactPanels);
  setupRunCombobox("a");
  setupRunCombobox("b");
  (window.visualViewport || window).addEventListener("resize", positionComparisonSettingOptions);
  window.visualViewport?.addEventListener("scroll", positionComparisonSettingOptions);
}

async function initializeBrowser() {
  initTheme();
  syncOpenAIUI();
  connectBrowserWidgets();
  restorePrefs(["pg-b-user"]);
  try {
    sessionState = await apiRequest("/session");
    const sess = sessionState;
    syncAuthUI();
    syncOpenAIUI();
    const url = new URL(location.href);
    const failure = url.searchParams.get("auth");
    if (sess.google_enabled && failure) {
      const errors = { failed: "Google 로그인 응답을 확인하지 못했습니다. 다시 시도하세요.",
        denied: "이 Google 계정에는 접근 권한이 없습니다.", unavailable: "Google 로그인에 연결하지 못했습니다." };
      setStatus("google-auth-status", errors[failure] || errors.failed, "error");
      url.searchParams.delete("auth");
      history.replaceState(null, "", url);
      showAccessPanel();
    } else if (sess.authentication_required && !sess.google_user) {
      showAccessPanel();
    }
  } catch {
    // The first authenticated request also handles a missing session.
  }
  if (sessionState.google_enabled && !sessionState.google_user) return false;
  pollJobs();
  return true;
}

export { JOB_KIND_LABELS, PAGE_SIZE, TRACE_TYPE_LABELS, apiRequest, changedFieldLines, closeModal, columnChart, compactLayout, confirmDialog, el, ensureIndexes, fmtMs, fmtRatio, fmtShort, fmtTime, h, hasServerOpenAI, hbar, hitRow, indexLabel, initializeBrowser, llmLabel, loadBrowserRoute, makeKvRow, makeRow, makeTag, manyIndexes, markListSelected, methodLabel, mixedMethods, mountChart, navigate, openModal, openaiApiKey, pairBar, parseHash, postLabel, qs, rankStrip, renderSelectableList, renderWaterfall, retrievalLabel, revealCompactDetail, setImage, setRouteParams, setStatus, shortModel, showAccessPanel, sizeLabel, stageKind, stageLabel, state, statusCls, statusLabel, sv, timingsToStages, whileLoading, withBusyButton };

export function handleThemeChange(e) {
  const theme = e.target.value;
  applyTheme(theme);
  try {
    if (theme === "system") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, theme);
  } catch { /* ignore storage errors */ }
}

export async function handleGoogleLogoutClick() {
  try {
    await apiRequest("/auth/logout", { method: "POST", binary: true });
    location.reload();
  } catch (err) {
    setStatus("google-auth-status", err.message, "error");
  }
}

export function handleCloseAccessClick() {
  return closeModal("access");
}

export function handleOpenaiModelRefreshClick() {
  return withBusyButton(el("openai-model-refresh"), async () => {
  setStatus("openai-model-cache-status", "OpenAI 모델 목록을 갱신하는 중입니다.", "loading");
  await loadOpenAIModels({ refresh: true });
}, "openai-model-cache-status");
}

export function handleOpenaiFormSubmit(e) {
  e.preventDefault();
  const val = el("openai-key").value.trim();
  if (!val) return;
  openaiApiKey = val;
  sessionStorage.setItem("rag-openai-api-key", openaiApiKey);
  el("openai-key").value = "";
  syncOpenAIUI();
  invalidateOpenAIModels();
  setStatus("openai-status", "OpenAI 키를 현재 브라우저 탭 세션에 저장했습니다.");
}

export function handleForgetOpenaiClick() {
  openaiApiKey = "";
  sessionStorage.removeItem("rag-openai-api-key");
  syncOpenAIUI();
  invalidateOpenAIModels();
  setStatus("openai-status", "세션에 저장된 OpenAI 키를 지웠습니다.");
}

export function handleToastCloseClick() { el("toast").hidden = true; }

export function openKeySettings() {
  openModal("access", "openai-key");
  loadOpenAIModels();
}

export { viewEl };
