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
const VIEWS = ["home", "rag-work", "playground", "lab", "traces", "experiments", "artifacts"];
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
  if (mode === "loading") message = ""; // 진행 중에는 글자 대신 스피너(whileLoading)를 보여 준다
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

/* ---------------- Auth & Keys UI ---------------- */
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

for (const dialog of document.querySelectorAll("dialog.modal")) {
  // 바깥(배경)을 누르면 닫는다
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  for (const btn of dialog.querySelectorAll("[data-close]")) btn.addEventListener("click", () => dialog.close());
}

function showAccessPanel() {
  const focus = sessionState.google_enabled ? (sessionState.google_user ? "google-logout" : "google-login") : "openai-key";
  openModal("access", focus);
}

function syncAuthUI() {
  const googleUser = sessionState.google_user;
  el("google-auth-card").hidden = !sessionState.google_enabled;
  el("google-login").hidden = Boolean(googleUser);
  el("google-logout").hidden = !googleUser;
  if (googleUser) setStatus("google-auth-status", googleUser);
  el("auth-pill").hidden = !sessionState.authentication_required;
  const dot = el("auth-dot");
  dot.classList.toggle("ready", Boolean(googleUser));
  dot.classList.toggle("warn", !googleUser);
  el("auth-pill-text").textContent = googleUser ? "Google 로그인 연결됨" : "Google 로그인 필요";
}

function syncOpenAIUI() {
  const hasKey = Boolean(openaiApiKey);
  el("openai-dot").classList.toggle("ready", hasKey);
  el("openai-pill-text").textContent = hasKey ? "OpenAI 키 있음" : "OpenAI 키 없음";
  if (el("pg-openai-note")) updateOpenAINotes();
}

/* ---------------- Routing ---------------- */
function parseHash() {
  const raw = location.hash.replace(/^#/, "");
  const [viewPart, queryPart] = raw.split("?");
  const fallbackView = location.pathname.replace(/\/+$/, "").toLowerCase() === "/artifacts" ? "artifacts" : "home";
  const view = VIEWS.includes(viewPart) ? viewPart : fallbackView;
  const params = new URLSearchParams(queryPart || "");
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

function renderRoute(event) {
  if (sessionState.google_enabled && !sessionState.google_user) {
    showAccessPanel();
    return;
  }
  const { view, params } = parseHash();
  for (const id of VIEWS) {
    viewEl(id).hidden = id !== view;
  }
  // 사용자가 화면을 옮겼을 때는 새 화면 제목으로 포커스를 옮겨 화면이 바뀐 것을 알린다
  if (event?.type === "hashchange" && state.lastView && state.lastView !== view) {
    viewEl(view).querySelector("h1")?.focus({ preventScroll: true });
  }
  state.lastView = view;
  for (const link of document.querySelectorAll(".main-nav a")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }

  const load = (task) => whileLoading(viewEl(view), task);
  if (view === "home") load(refreshHome);
  else if (view === "rag-work") renderWorkRoute(params);
  else if (view === "playground") load(() => initPlayground());
  else if (view === "lab") load(() => initLab(params));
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
  if (!confirm(`${what}를 비울까요? 인덱스·실행 기록·산출물은 지우지 않습니다. 다음 실행은 해당 단계를 다시 계산합니다.`)) return;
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
  return previewLink(`#lab?${qs({ doc: file, page })}`, `PDF ${page}쪽 보기`,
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
function quickMethod(cfg) {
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

function updateOpenAINotes() {
  const noKey = !openaiApiKey;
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

function loadOpenAIModels() {
  if (modelCatalog.pending) return modelCatalog.pending;
  if (modelCatalog.data && Date.now() < modelCatalog.until) return Promise.resolve(modelCatalog.data);
  const controller = new AbortController();
  modelCatalog.controller = controller;
  modelCatalog.pending = apiRequest("/llm/models", { sendOpenAI: true, signal: controller.signal })
    .catch(() => ({ status: "unavailable", options: [], embedding_options: [] }))
    .then((data) => {
      if (modelCatalog.controller === controller) {
        modelCatalog.data = data;
        modelCatalog.until = Date.now() + (data.status === "ok" ? 60_000 : 5_000);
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
  if (el("pg-provider").value === "openai" || el("embed-provider").value === "openai"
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

/* ============================================================================
 * 3. DOCUMENT & ANALYSIS LAB (PDF, Chunking, Embedding, Retrieval)
 * ========================================================================== */
async function initLab(params = new URLSearchParams()) {
  try {
    const [docs, indexes] = await Promise.all([
      apiRequest("/documents"),
      apiRequest("/indexes").catch(() => []),
    ]);
    state.documents = docs;
    state.indexes = indexes;
    populateDocSelect("pdf-doc-select", docs);
    populateDocSelect("chunk-doc-select", docs);
    await prepareChunkEditor();
    populateIndexSelect("ret-index", indexes);
    syncEmbeddingModels();
    if (["pdf", "chunking", "embedding", "retrieval"].includes(params.get("tab")) && !params.get("doc")) switchLabTab(params.get("tab"));
    if (!docs.length) {
      setStatus("pdf-status", "data/pdfs/에 등록된 PDF 문서가 없습니다.");
      return;
    }
    const wantDoc = params.get("doc");
    const wantPage = Number(params.get("page")) || 1;
    if (wantDoc && docs.includes(wantDoc)) {
      switchLabTab("pdf");
      el("pdf-doc-select").value = wantDoc;
      if (pdfView.doc === wantDoc && pdfView.pageCount) scrollToPdfPage(wantPage);
      else await openPdfDocument(wantDoc, wantPage);
    } else if (!pdfView.doc) {
      await openPdfDocument(el("pdf-doc-select").value, 1);
    }
  } catch (err) {
    setStatus("pdf-status", err.message, "error");
  }
}

function populateDocSelect(selectId, docs) {
  const sel = el(selectId);
  const prev = sel.value;
  if (!docs.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "PDF 없음";
    sel.replaceChildren(opt);
    return;
  }
  sel.replaceChildren(...docs.map((name) => {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    return opt;
  }));
  if (prev && docs.includes(prev)) sel.value = prev;
}

function switchLabTab(tabName) {
  for (const btn of document.querySelectorAll("[data-lab-tab]")) {
    btn.setAttribute("aria-selected", String(btn.dataset.labTab === tabName));
  }
  for (const name of ["pdf", "chunking", "embedding", "retrieval"]) {
    el(`lab-${name}`).hidden = name !== tabName;
  }
  setRouteParams(tabName === "pdf" ? { tab: null } : { tab: tabName, doc: null, page: null });
}

/* ---------------- PDF 연속 보기 ----------------
 * 모든 쪽의 자리를 먼저 만들고, 화면 근처에 온 쪽만 불러온다(지연 로딩).
 * 스크롤하면 현재 쪽에 맞춰 목차가 강조·펼쳐지고, 목차를 누르면 그 쪽으로 이동한다. */
const PDF_CACHE_SIZE = 40;
const PDF_CONCURRENCY = 3;
const pdfView = {
  gen: 0, doc: null, pageCount: 0, ratio: 0.707,
  toc: [], tocBase: 2, tocItems: [], activeToc: -1, pinnedToc: -1,
  cache: new Map(), queue: [], inflight: new Set(), observer: null,
  current: 0, scrollRaf: 0,
};

function pdfPath(page) {
  return `/documents/${encodeURIComponent(pdfView.doc)}/pages/${page}?${qs({
    strip_breadcrumb: el("pdf-strip-bc").checked,
    extract_tables: el("pdf-extract-tables").checked,
    extract_images: el("pdf-extract-images").checked,
    parser: el("pdf-parser").value,
  })}`;
}

function imageRatio(src) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve(img.naturalWidth && img.naturalHeight ? img.naturalWidth / img.naturalHeight : 0.707);
    img.onerror = () => resolve(0.707);
    img.src = src;
  });
}

function pdfCachePut(page, data) {
  pdfView.cache.delete(page);
  pdfView.cache.set(page, data);
  while (pdfView.cache.size > PDF_CACHE_SIZE) pdfView.cache.delete(pdfView.cache.keys().next().value);
}

async function openPdfDocument(filename, startPage = 1) {
  const gen = ++pdfView.gen;
  pdfView.observer?.disconnect();
  Object.assign(pdfView, { doc: filename, cache: new Map(), pending: new Map(), queue: [], inflight: new Set(), current: 0, activeToc: -1, pinnedToc: -1 });
  setStatus("pdf-status", "문서를 여는 중", "loading");
  try {
    let first;
    try {
      first = await apiRequest(pdfPath(Math.max(1, startPage)));
    } catch (err) {
      if (err.status !== 404 || startPage === 1) throw err;
      startPage = 1;
      first = await apiRequest(pdfPath(1));
    }
    if (gen !== pdfView.gen) return;
    pdfView.pageCount = first.document?.page_count || 1;
    pdfView.ratio = await imageRatio(first.image);
    if (gen !== pdfView.gen) return;
    pdfCachePut(first.page.pdf_page, first);
    el("pdf-doc-meta").textContent = first.document?.title || filename;
    el("pdf-page-total").textContent = `/ ${pdfView.pageCount.toLocaleString("ko")}쪽`;
    el("pdf-page-num").max = pdfView.pageCount;
    buildPdfToc(first.toc || []);
    buildPdfPages();
    el("pdf-result").hidden = false;
    scrollToPdfPage(startPage);
    updateCurrentPdfPage();
    // 처음 화면에 보이는 쪽은 이미지까지 다 받은 뒤에 보여 준다
    await Promise.all(visiblePdfPages().map(async (page) => {
      const data = await fetchPdfPage(page);
      if (gen === pdfView.gen) await renderPdfPage(page, data);
    }));
    setStatus("pdf-status");
  } catch (err) {
    if (gen === pdfView.gen) setStatus("pdf-status", err.message, "error");
  }
}

function buildPdfPages() {
  const scroller = el("pdf-scroll");
  scroller.style.setProperty("--ratio", String(pdfView.ratio));
  const frag = document.createDocumentFragment();
  for (let p = 1; p <= pdfView.pageCount; p += 1) {
    frag.append(h("section", { class: "pdf-page", "data-page": p, "aria-label": `${p}쪽` },
      h("div", { class: "pdf-page-head" },
        h("span", { class: "pdf-page-no", text: `p.${p}` }),
        h("span", { class: "pdf-page-info" })),
      h("div", { class: "pdf-page-body" },
        h("div", { class: "pdf-img-wrap loading" }, h("img", { alt: `PDF ${p}쪽`, decoding: "async" })),
        h("div", { class: "pdf-text" },
          h("div", { class: "pdf-text-inner" },
            h("details", { class: "pdf-extracted-images details-block", hidden: true, open: true },
              h("summary", {}), h("div", { class: "pdf-extracted-gallery" })),
            h("pre", { class: "code-box", tabindex: 0, role: "region", "aria-label": `${p}쪽 추출 텍스트` }),
            h("details", { class: "pdf-extracted-tables details-block", hidden: true },
              h("summary", { text: "추출된 표" }), h("pre", { class: "code-box" })))))));
  }
  scroller.replaceChildren(frag);
  pdfView.observer = new IntersectionObserver(onPdfIntersect, { root: scroller, rootMargin: "1200px 0px" });
  for (const sec of scroller.children) pdfView.observer.observe(sec);
}

function onPdfIntersect(entries) {
  for (const entry of entries) {
    const sec = entry.target;
    const page = Number(sec.dataset.page);
    if (entry.isIntersecting) {
      sec.dataset.want = "1";
      requestPdfPage(page);
    } else {
      sec.dataset.want = "";
      pdfView.queue = pdfView.queue.filter((q) => q !== page);
      unloadPdfPage(sec);
    }
  }
}

function visiblePdfPages() {
  const scroller = el("pdf-scroll");
  const bottom = scroller.scrollTop + scroller.clientHeight;
  const pages = [];
  for (let p = Math.max(1, (pdfView.current || 1) - 1); p <= pdfView.pageCount; p += 1) {
    const sec = scroller.children[p - 1];
    if (sec.offsetTop > bottom) break;
    if (sec.offsetTop + sec.offsetHeight >= scroller.scrollTop) pages.push(p);
  }
  return pages.slice(0, 4);
}

/** 한 쪽 요청. 같은 쪽을 동시에 두 번 부르지 않는다 */
function fetchPdfPage(page) {
  if (pdfView.cache.has(page)) return Promise.resolve(pdfView.cache.get(page));
  if (pdfView.pending.has(page)) return pdfView.pending.get(page);
  const gen = pdfView.gen;
  const req = apiRequest(pdfPath(page))
    .then((data) => {
      if (gen === pdfView.gen) pdfCachePut(page, data);
      return data;
    })
    .finally(() => { if (gen === pdfView.gen) pdfView.pending.delete(page); });
  pdfView.pending.set(page, req);
  return req;
}

function requestPdfPage(page) {
  const cached = pdfView.cache.get(page);
  if (cached) {
    renderPdfPage(page, cached);
    return;
  }
  if (pdfView.inflight.has(page) || pdfView.pending.has(page) || pdfView.queue.includes(page)) return;
  pdfView.queue.push(page);
  pumpPdfQueue();
}

function pumpPdfQueue() {
  while (pdfView.inflight.size < PDF_CONCURRENCY && pdfView.queue.length) {
    const page = pdfView.queue.pop(); // 가장 최근에 화면에 들어온 쪽부터
    const gen = pdfView.gen;
    pdfView.inflight.add(page);
    fetchPdfPage(page)
      .then((data) => {
        if (gen !== pdfView.gen) return;
        if (el("pdf-scroll").children[page - 1]?.dataset.want) renderPdfPage(page, data);
      })
      .catch((err) => {
        if (gen === pdfView.gen) setStatus("pdf-status", `${page}쪽: ${err.message}`, "error");
      })
      .finally(() => {
        if (gen !== pdfView.gen) return;
        pdfView.inflight.delete(page);
        pumpPdfQueue();
      });
  }
}

/** 쪽 하나를 그린다. 이미지가 준비되면 스피너를 걷는다(돌려주는 Promise로 기다릴 수 있음) */
function renderPdfPage(page, data) {
  const sec = el("pdf-scroll").children[page - 1];
  if (!sec) return Promise.resolve();
  const wrap = sec.querySelector(".pdf-img-wrap");
  const img = wrap.querySelector("img");
  const ready = setImage(img, data.image).then(() => {
    if (img.getAttribute("src") === data.image) wrap.classList.remove("loading");
  });
  const pg = data.page || {};
  sec.querySelector(".pdf-page-info").textContent =
    [pg.printed_page ? `인쇄 ${pg.printed_page}쪽` : null, pg.section_title].filter(Boolean).join(" · ");
  sec.querySelector(".pdf-text-inner > pre").textContent = pg.text || "(추출된 텍스트 없음)";
  const figures = sec.querySelector(".pdf-extracted-images");
  const images = data.images || [];
  figures.hidden = images.length === 0;
  figures.querySelector("summary").textContent = `추출된 그림 (${images.length})`;
  figures.querySelector(".pdf-extracted-gallery").replaceChildren(...figureThumbnails(images, pg.source_file || pdfView.doc, page));
  const tables = sec.querySelector(".pdf-extracted-tables");
  tables.hidden = !pg.tables?.length;
  if (pg.tables?.length) tables.querySelector("pre").textContent = JSON.stringify(pg.tables, null, 2);
  return ready;
}

function figureThumbnails(images, filename, page) {
  return images.map((image, i) => {
    const caption = image.table_cell?.description;
    const label = caption || `${image.kind === "figure" ? "전체 그림" : "추출된 그림"} ${i + 1}`;
    return h("figure", {},
      h("button", { type: "button", class: "pdf-figure-thumb", "aria-label": `${label} 크게 보기`,
        onclick: () => openExtractedFigure(image, label, filename, page) },
        h("img", { alt: "", src: image.data_url, decoding: "async", loading: "lazy" })),
      caption ? h("figcaption", { text: caption }) : null);
  });
}

function openExtractedFigure(image, label, filename, page) {
  el("pdf-figure-title").textContent = label;
  el("pdf-figure-page").textContent = `${filename} · PDF ${page}쪽`;
  const preview = el("pdf-figure-image");
  preview.alt = label;
  preview.src = image.data_url;
  openModal("pdf-figure-preview", "pdf-figure-close");
}

function unloadPdfPage(sec) {
  const wrap = sec.querySelector(".pdf-img-wrap");
  wrap.querySelector("img").removeAttribute("src");
  wrap.classList.add("loading");
  sec.querySelector(".pdf-text-inner > pre").textContent = "";
  sec.querySelector(".pdf-extracted-images").hidden = true;
  sec.querySelector(".pdf-extracted-gallery").replaceChildren();
}

function scrollToPdfPage(page, smooth = false) {
  const scroller = el("pdf-scroll");
  const target = Math.min(Math.max(1, Number(page) || 1), pdfView.pageCount);
  const sec = scroller.children[target - 1];
  if (!sec) return;
  // 가까운 쪽(3쪽 이내)만 부드럽게 넘기고, 먼 쪽은 바로 이동한다(지나치는 쪽을 불러오지 않도록)
  const near = Math.abs(target - (pdfView.current || target)) <= 3;
  scroller.scrollTo({ top: sec.offsetTop - 12, behavior: smooth && near && !matchMedia("(prefers-reduced-motion: reduce)").matches ? "smooth" : "auto" });
}

/** 스크롤 위치에서 현재 쪽 찾기: 화면 위쪽 30% 지점에 걸친 쪽 */
function updateCurrentPdfPage() {
  const scroller = el("pdf-scroll");
  const pages = scroller.children;
  if (!pages.length) return;
  const y = scroller.scrollTop + scroller.clientHeight * 0.3;
  let lo = 0;
  let hi = pages.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (pages[mid].offsetTop <= y) lo = mid; else hi = mid - 1;
  }
  const page = lo + 1;
  if (page === pdfView.current) return;
  pdfView.current = page;
  if (document.activeElement !== el("pdf-page-num")) el("pdf-page-num").value = page;
  syncPdfToc(page);
}

/* 목차 트리: [level, title, page] → 부모 관계 */
function buildPdfToc(raw) {
  const entries = raw.map(([level, title, page], i) => ({ i, level, title, page, parent: -1, hasKids: false }));
  const stack = [];
  for (const e of entries) {
    while (stack.length && stack[stack.length - 1].level >= e.level) stack.pop();
    if (stack.length) {
      e.parent = stack[stack.length - 1].i;
      entries[e.parent].hasKids = true;
    }
    stack.push(e);
  }
  const minLevel = Math.min(...entries.map((e) => e.level));
  // 최상위가 문서 제목 하나뿐이면 그 아래 단계부터 기본으로 보여 준다
  pdfView.tocBase = entries.filter((e) => e.level === minLevel).length === 1 ? minLevel + 1 : minLevel;
  pdfView.toc = entries;
  el("pdf-toc-count").textContent = entries.length ? `${entries.length}개 항목` : "";
  const list = h("ul", {});
  pdfView.tocItems = entries.map((e) => {
    const btn = h("button", {
      type: "button", class: `toc-item ${e.hasKids ? "has-kids" : ""}`, title: `${e.title} · ${e.page}쪽`,
      style: `--depth:${Math.max(0, e.level - pdfView.tocBase)}`,
      disabled: e.page < 1 ? true : null,
    }, h("span", { class: "toc-title", text: e.title }), h("span", { class: "toc-page", text: e.page > 0 ? String(e.page) : "" }));
    btn.addEventListener("click", () => {
      pdfView.pinnedToc = e.i;
      setActivePdfToc(e.i);
      scrollToPdfPage(e.page, true);
    });
    const li = h("li", {}, btn);
    list.append(li);
    return li;
  });
  el("pdf-toc-list").replaceChildren(entries.length ? list : h("p", { class: "empty", text: "이 PDF에는 목차가 없습니다." }));
  setActivePdfToc(-1, true);
}

function syncPdfToc(page) {
  const toc = pdfView.toc;
  if (!toc.length) return;
  // 같은 쪽에 항목이 여러 개면, 방금 누른 항목을 유지한다
  if (pdfView.pinnedToc >= 0 && toc[pdfView.pinnedToc].page === page) {
    setActivePdfToc(pdfView.pinnedToc);
    return;
  }
  pdfView.pinnedToc = -1;
  let idx = -1;
  for (const e of toc) if (e.page > 0 && e.page <= page) idx = e.i;
  setActivePdfToc(idx);
}

function setActivePdfToc(idx, force = false) {
  if (idx === pdfView.activeToc && !force) return;
  pdfView.activeToc = idx;
  const toc = pdfView.toc;
  const path = new Set();
  for (let i = idx; i >= 0; i = toc[i].parent) path.add(i);
  toc.forEach((e, i) => {
    const li = pdfView.tocItems[i];
    const btn = li.firstChild;
    li.hidden = !(e.level <= pdfView.tocBase || path.has(e.parent));
    btn.classList.toggle("open", path.has(i) && e.hasKids);
    btn.classList.toggle("in-path", path.has(i) && i !== idx);
    if (i === idx) btn.setAttribute("aria-current", "true"); else btn.removeAttribute("aria-current");
  });
  // 강조된 항목이 목차 영역 안에 보이게
  const nav = el("pdf-toc-list");
  const btn = idx >= 0 ? pdfView.tocItems[idx].firstChild : null;
  if (btn && nav.clientHeight) {
    const top = btn.offsetTop;
    if (top < nav.scrollTop + 8 || top > nav.scrollTop + nav.clientHeight - btn.offsetHeight - 8) {
      nav.scrollTop = Math.max(0, top - nav.clientHeight / 3);
    }
  }
}

/* ---------------- Chunking Lab: 청킹 계층 편집 + 계층별 미리보기 ---------------- */
async function prepareChunkEditor() {
  if (state.chunkEditor) return;
  await ensureOperators();
  if (!state.defaultConfig) state.defaultConfig = await apiRequest("/config/default");
  state.chunkEditor = buildPipelineEditor(el("chunk-pipeline"), { parts: ["chunking"], scope: "chunking", open: ["chunking"],
    onChange: (cfg) => chunkCfgSummary(cfg) });
  state.chunkEditor.set(state.defaultConfig);
  chunkCfgSummary(state.defaultConfig);
  loadPresets(state.defaultConfig).then((list) => presetSelect(el("chunk-preset"), list, (p) => {
    const cur = state.chunkEditor.get();
    state.chunkEditor.set({ ...cur, chunking: p.config.chunking });
    chunkCfgSummary(p.config);
  })).catch(() => {});
}

function chunkCfgSummary(cfg) {
  const levels = cfg?.chunking?.levels || [];
  el("chunk-cfg-summary").textContent = `청킹 계층 설정 · ${levels.map((lv) => `${lv.name}(${lv.steps.map((s) => s.op).join("→")})`).join(" ⊃ ")}`;
  el("chunk-cfg-summary").setAttribute("data-tip", partSummary("chunking", cfg));
}

const LEVEL_TONES = ["s1", "s2", "s3", "s4"];

/** 쪽 범위 안에서 청크가 차지하는 위치를 계층별 띠로 (겹침·부모 경계가 한눈에) */
function chunkLanes(res) {
  const start = res.page_start ?? 0;
  const end = res.page_end ?? (start + (res.page_text || "").length);
  const span = Math.max(1, end - start);
  return res.levels.map((lv, li) => {
    const items = res.by_level[lv] || [];
    const lane = h("div", { class: "lane-track" }, ...items.map((c, i) => {
      const a = Math.max(c.char_start, start);
      const b = Math.min(c.char_end, end);
      return h("button", { type: "button", class: `lane-seg ${LEVEL_TONES[li % 4]} ${i % 2 ? "alt" : ""}`,
        style: `left:${((a - start) / span) * 100}%;width:${Math.max(0.6, ((b - a) / span) * 100)}%`,
        "data-tip": `${lv} ${i + 1} · ${c.text.length}자 · 문자 ${c.char_start}–${c.char_end}${c.char_start < start ? " (앞 쪽에서 이어짐)" : ""}${c.char_end > end ? " (다음 쪽으로 이어짐)" : ""}`,
        "aria-label": `${lv} 청크 ${i + 1}로 이동`,
        onclick: () => document.getElementById(`chunk-row-${lv}-${i}`)?.scrollIntoView({ block: "nearest" }) });
    }));
    return h("div", { class: "lane" }, h("span", { class: "lane-label mono", text: lv }), lane);
  });
}

async function runChunkingLab(event) {
  event.preventDefault();
  const filename = el("chunk-doc-select").value;
  if (!filename || !state.chunkEditor) return;
  const check = await state.chunkEditor.resolve();
  if (check && !check.ok) {
    setStatus("chunk-status", `청킹 설정을 확인하세요 · ${check.errors.join(" · ")}`, "error");
    el("chunk-cfg-details").open = true;
    return;
  }
  setStatus("chunk-status", "청킹 결과를 계산하는 중입니다...", "loading");
  const pipeline = {
    parse: { op: el("chunk-parser").value, params: {} },
    chunking: check?.config?.chunking || state.chunkEditor.get().chunking,
  };
  try {
    const res = await apiRequest("/labs/chunking", {
      method: "POST",
      body: {
        filename,
        page: Number(el("chunk-page").value),
        ...pipeline,
      },
    });
    el("chunk-result").hidden = false;
    const statsBox = el("chunk-stats");
    statsBox.replaceChildren();
    for (const lv of res.levels) {
      const st = res.level_stats[lv] || {};
      statsBox.append(makeKvRow(`${lv} 청크 수`, st.count ?? 0), makeKvRow(`${lv} 평균 글자`, st.chars_avg ?? "-"));
      if (st.with_parent) statsBox.append(makeKvRow(`${lv} 부모 있음`, `${st.with_parent}/${st.count}`));
      if (st.children_avg) statsBox.append(makeKvRow(`${lv} 자식 평균`, st.children_avg));
    }
    el("chunk-page-text").textContent = res.page_text || "(이 페이지에 추출된 텍스트가 없습니다.)";

    const all = res.levels.flatMap((lv) => res.by_level[lv] || []);
    el("chunk-count").textContent = res.levels.map((lv) => `${lv} ${(res.by_level[lv] || []).length}`).join(" · ");
    el("chunk-lanes").replaceChildren(...(all.length ? chunkLanes(res) : []));
    const byId = new Map(all.map((c) => [c.chunk_id, c]));
    const longest = Math.max(1, ...all.map((c) => c.text.length));
    el("chunk-list").replaceChildren(...res.levels.map((lv, li) => {
      const items = res.by_level[lv] || [];
      return h("section", { class: "chunk-level" },
        h("h3", { class: "sub-label" }, h("span", { class: `swatch ${LEVEL_TONES[li % 4]}` }), `계층 ${lv} · ${items.length}개`),
        h("ul", { class: "rows" }, ...items.map((c, i) => {
          const parent = c.parent_id ? byId.get(c.parent_id) : null;
          const row = makeRow({
            rank: i + 1,
            title: c.section_title || `청크 ${i + 1}`,
            tip: c.chunk_id,
            aside: h("span", { class: "tag", text: `${c.text.length}자 · ${c.token_count} tok` }),
            meta: [`p.${(c.pdf_pages || []).join(", ")}`, c.parent_id ? `부모 ${parent ? `${parent.section_title || ""} (${parent.text.length}자)` : "다른 쪽"}` : null,
              c.child_ids?.length ? `자식 ${c.child_ids.length}개` : null, c.method].filter(Boolean).join(" · "),
            bar: { pct: c.text.length / longest * 100, cls: "", tip: `${c.text.length}자` },
            body: c.text,
          });
          row.id = `chunk-row-${lv}-${i}`;
          const tooLong = Array.from(c.text).length > 4000;
          row.querySelector(".row-main").append(h("button", {
            type: "button", class: "btn btn-sm chunk-embed-action",
            text: tooLong ? "임베딩 입력 한도 초과 (4,000자)" : "이 청크를 임베딩에 추가",
            disabled: tooLong, onclick: () => addEmbeddingChunk(c, `${filename} · PDF ${(c.pdf_pages || []).join(", ")}쪽 · ${lv} ${i + 1}`, pipeline),
          }));
          return row;
        })));
    }));
    setStatus("chunk-status");
  } catch (err) {
    setStatus("chunk-status", err.message, "error");
  }
}

const EMBEDDING_MODELS = {
  sentence_transformers: ["intfloat/multilingual-e5-small", "BAAI/bge-m3"],
  hash: ["hash"],
};
const embeddingSelections = new Map();
const embeddingChunks = new Map();

function indexedEmbeddingModels() {
  return state.indexes.flatMap((index) => index.pipeline?.indexes?.map((item) => item.embedder).filter(Boolean) ||
    (index.embed_config?.provider ? [{ op: index.embed_config.provider, params: index.embed_config }] : []));
}

function showEmbeddingModelInput() {
  const custom = el("embed-model").value === "custom";
  el("embed-custom-label").hidden = !custom;
  el("embed-custom-model").required = custom;
  el("embed-hash-note").hidden = el("embed-provider").value !== "hash";
}

function syncEmbeddingModels(load = true) {
  const provider = el("embed-provider").value;
  const select = el("embed-model");
  const standard = opInfo("embed", provider)?.schema.properties.model?.default;
  const configured = provider === "hash" ? [] : indexedEmbeddingModels()
    .filter((item) => item.op === provider).map((item) => item.params?.model);
  const models = provider === "openai" ? (modelCatalog.data?.embedding_options || [])
    : [...new Set([standard, ...(EMBEDDING_MODELS[provider] || []), ...configured].filter(Boolean))];
  select.replaceChildren(...models.map((model) => h("option", { value: model, text: model })));
  if (provider !== "hash") select.append(h("option", { value: "custom", text: "직접 입력" }));
  const saved = embeddingSelections.get(provider);
  if (Array.from(select.options).some((option) => option.value === saved)) select.value = saved;
  showEmbeddingModelInput();
  updateOpenAINotes();
  if (provider === "openai" && load) loadOpenAIModels();
}

function renderEmbeddingChunks() {
  const wrap = el("embed-selected");
  wrap.hidden = !embeddingChunks.size;
  wrap.replaceChildren(h("h3", { class: "sub-label", text: `청킹에서 가져온 조각 ${embeddingChunks.size}개` }),
    h("ul", { class: "embedding-selection" }, ...Array.from(embeddingChunks, ([key, item]) => h("li", {},
      h("div", {}, h("span", { class: "mono small faint", text: item.label }),
        h("p", { text: item.text.length > 130 ? `${item.text.slice(0, 130)}…` : item.text })),
      h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "제거", "aria-label": `${item.label} 제거`,
        onclick: () => {
          embeddingChunks.delete(key);
          renderEmbeddingChunks();
          el("embed-result").hidden = true;
          clearEmbeddingSearch();
        } })))));
}

function addEmbeddingChunk(chunk, label, pipeline) {
  if (!embeddingChunks.has(chunk.chunk_id) && embeddingChunks.size >= 32) {
    setStatus("chunk-status", "임베딩 탭에서 청크를 제거한 뒤 다시 추가하세요. 최대 32개까지 비교할 수 있습니다.", "error");
    return;
  }
  embeddingChunks.delete(chunk.chunk_id);
  embeddingChunks.set(chunk.chunk_id, { label, text: chunk.text, chunk, pipeline,
    setup: JSON.stringify({ ...pipeline, level: chunk.level }) });
  renderEmbeddingChunks();
  el("embed-result").hidden = true;
  clearEmbeddingSearch();
  switchLabTab("embedding");
  el("embed-query").focus();
}

function currentEmbedding() {
  const provider = el("embed-provider").value;
  const value = el("embed-model").value;
  const model = value === "custom" ? el("embed-custom-model").value.trim() : value;
  if (!model) throw new Error("임베딩 모델을 선택하거나 이름을 입력하세요.");
  const configured = indexedEmbeddingModels().find((item) => item.op === provider && item.params?.model === model);
  const embed = { ...configured?.params, provider, model };
  if (provider === "sentence_transformers" && !configured && !/e5-/i.test(model)) {
    embed.query_prefix = "";
    embed.passage_prefix = "";
  }
  return embed;
}

async function runEmbeddingLab(event) {
  event.preventDefault();
  clearEmbeddingSearch();
  const candidates = [...embeddingChunks.values(),
    ...el("embed-texts").value.split("\n").map((s) => s.trim()).filter(Boolean).map((text) => ({ text }))];
  const texts = candidates.map((item) => item.text);
  if (!texts.length || texts.length > 32 || texts.some((text) => Array.from(text).length > 4000)) {
    setStatus("embed-status", "텍스트를 1~32개 추가하세요. 각 항목은 최대 4,000자입니다.", "error");
    return;
  }
  const query = el("embed-query").value.trim();
  el("embed-result").hidden = true;
  setStatus("embed-status", "임베딩과 코사인 유사도를 계산하는 중입니다...", "loading");
  try {
    const embed = currentEmbedding();
    const res = await apiRequest("/labs/embedding", {
      method: "POST",
      sendOpenAI: true,
      body: { texts, embed, query: query || null },
    });
    el("embed-result").hidden = false;
    el("embed-meta").textContent = `${res.model} · ${res.dim}차원`;
    const scores = res.query_similarity || [];
    const ranking = el("embed-ranking");
    ranking.hidden = !scores.length;
    el("embed-result-title").textContent = scores.length ? "질문과 가까운 순서" : "텍스트 간 코사인 유사도";
    el("embed-pairwise").open = !scores.length;
    ranking.replaceChildren(...scores.map((score, i) => ({ score, i })).sort((a, b) => b.score - a.score)
      .map(({ score, i }, rank) => makeRow({ rank: rank + 1, title: `T${i + 1} · ${candidates[i].label || texts[i].slice(0, 72)}`,
        aside: h("span", { class: "mono", text: score.toFixed(3) }),
        body: candidates[i].label ? texts[i].slice(0, 180) : null })));

    const table = el("embed-matrix");
    table.replaceChildren();
    const thead = document.createElement("thead");
    const htr = document.createElement("tr");
    const corner = document.createElement("th");
    corner.textContent = "#";
    htr.append(corner);
    texts.forEach((_, i) => {
      const th = document.createElement("th");
      th.textContent = `T${i + 1}`;
      htr.append(th);
    });
    thead.append(htr);

    const tbody = document.createElement("tbody");
    (res.similarity || []).forEach((row, i) => {
      const tr = document.createElement("tr");
      const label = document.createElement("th");
      label.textContent = `T${i + 1}: ${texts[i].slice(0, 24)}`;
      label.title = candidates[i].label || texts[i];
      tr.append(label);
      row.forEach((val, j) => {
        const v = Math.max(0, Math.min(1, Number(val)));
        const td = h("td", { class: `mono cell ${v > 0.6 ? "hi" : ""}`, style: `--v:${v}`, text: Number(val).toFixed(3),
          "data-tip": `T${i + 1} ↔ T${j + 1}: ${Number(val).toFixed(4)}` });
        tr.append(td);
      });
      tbody.append(tr);
    });
    table.append(thead, tbody);

    el("embed-vectors").textContent = JSON.stringify(
      (res.vectors || []).map((v, i) => ({ text: `T${i + 1}`, head8: v.slice(0, 8).map((n) => Number(n.toFixed(5))) })),
      null,
      2,
    );
    showEmbeddingSearch(query, embed, candidates);
    setStatus("embed-status");
  } catch (err) {
    setStatus("embed-status", err.message, "error");
  }
}

let embeddingSearch = null;
const embeddingIndexJobs = new Map();

function clearEmbeddingSearch() {
  embeddingSearch = null;
  el("embed-live").hidden = true;
}

function showEmbeddingSearch(question, embed, candidates) {
  const selected = candidates.filter((item) => item.chunk);
  const reference = selected.at(-1);
  if (!question || !reference) return;
  const { provider, ...params } = embed;
  const config = {
    ...structuredClone(state.defaultConfig), ...reference.pipeline, mode: "rag",
    indexes: [{ name: "chunk", level: reference.chunk.level, represent: { op: "text", params: { section_path: false } },
      embedder: { op: provider, params } }],
  };
  embeddingSearch = { question, config, selected: selected.filter((item) => item.setup === reference.setup) };
  el("embed-live-settings").textContent = [opLabel("parse", config.parse.op), `색인 대상 ${reference.chunk.level}`, partSummary("chunking", config),
    `${opLabel("embed", provider)} · ${params.model}`].join(" · ");
  el("embed-live-scope").textContent = "마지막으로 가져온 청크의 설정으로 등록된 PDF 전체를 검색합니다. 같은 인덱스가 있으면 재사용합니다."
    + (provider === "openai" ? " 인덱스를 새로 빌드할 때는 서버의 OpenAI 키를 사용합니다." : "");
  el("embed-live-summary").hidden = true;
  el("embed-live-answer").hidden = true;
  el("embed-live-artifact").hidden = true;
  setStatus("embed-live-status");
  el("embed-live").hidden = false;
}

async function searchFromEmbedding() {
  const run = embeddingSearch;
  if (!run) return;
  const button = el("embed-live-run");
  button.disabled = true;
  el("embed-live-summary").hidden = true;
  el("embed-live-answer").hidden = true;
  el("embed-live-artifact").hidden = true;
  setStatus("embed-live-status", "같은 설정의 인덱스를 확인하는 중입니다.");
  try {
    const resolved = await apiRequest("/config/resolve", { method: "POST", body: { config: run.config, scope: "offline" } });
    if (run !== embeddingSearch) return;
    if (!resolved.ok || !resolved.index_version) throw new Error(resolved.errors?.join(" · ") || "색인할 PDF가 없습니다.");
    const user = el("pg-user").value.trim() || "web";
    const indexVersion = await getEmbeddingIndex(run, resolved, user);
    if (run !== embeddingSearch || !indexVersion) return;
    setStatus("embed-live-status", "선택한 모델과 청킹 설정으로 문서 전체를 검색하는 중입니다.");
    const result = await apiRequest("/query", { method: "POST", sendOpenAI: true,
      body: { question: run.question, index_version: indexVersion, config: resolved.config, user,
        generate: false, include_context: true } });
    if (run !== embeddingSearch) return;
    if (result.error) throw new Error(result.error);
    renderEmbeddingSearch(run, result, indexVersion);
    setStatus("embed-live-status", `인덱스 ${indexVersion}`);
  } catch (err) {
    if (run === embeddingSearch) setStatus("embed-live-status", err.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function getEmbeddingIndex(run, resolved, user) {
  const version = resolved.index_version;
  if (resolved.index_status === "ready") return version;
  let jobId = embeddingIndexJobs.get(version);
  if (!jobId && resolved.index_status !== "building") {
    const response = await apiRequest("/indexes", { method: "POST", body: { config: resolved.config, user } });
    jobId = response.job_id;
    embeddingIndexJobs.set(version, jobId);
    watchJob(jobId);
  }
  while (run === embeddingSearch) {
    if (jobId) {
      const job = await apiRequest(`/jobs/${encodeURIComponent(jobId)}`);
      if (job.status === "done" || job.status === "failed") {
        embeddingIndexJobs.delete(version);
        if (job.status === "done") return job.result.index_version;
        throw new Error(job.error?.split("\n")[0] || "인덱스 빌드에 실패했습니다.");
      }
      setStatus("embed-live-status", job.progress || (job.status === "queued" ? "인덱스 빌드 대기 중입니다." : "문서 전체를 색인하는 중입니다."));
    } else {
      const indexes = await apiRequest("/indexes");
      const index = indexes.find((item) => item.index_version === version);
      if (index?.status === "ready") return version;
      if (index?.status !== "building") throw new Error("인덱스 빌드가 중단되었습니다. 다시 검색을 눌러 주세요.");
      setStatus("embed-live-status", "같은 설정의 인덱스 빌드가 진행 중입니다.");
    }
    await new Promise((resolve) => setTimeout(resolve, 2200));
  }
  return null;
}

function renderEmbeddingSearch(run, result, indexVersion) {
  const hits = result.retrieval || [];
  const evidence = new Set((result.context || []).map((record) => record.chunk_id));
  const matches = (hit) => run.selected.some(({ chunk }) => hit.level === chunk.level && hit.source_file === chunk.source_file
    && hit.char_start === chunk.char_start && hit.char_end === chunk.char_end);
  const selected = new Set(hits.filter(matches).map((hit) => hit.chunk_id));
  el("embed-live-summary").textContent = `검색 결과 ${hits.length}개 · 미리 본 청크 ${selected.size}개 · 문맥에 선택된 청크 ${evidence.size}개`;
  el("embed-live-summary").hidden = false;
  el("embed-live-answer").href = `#playground?${qs({ index: indexVersion, q: run.question })}`;
  el("embed-live-answer").hidden = false;
  const button = el("embed-live-artifact");
  button.hidden = !result.run_id;
  button.onclick = () => openArtifactPreview(`runs/${result.run_id}.json`, 1, { title: "실제 검색 결과", selected });
}

function currentSearchSetting() {
  return { method: el("ret-method").value, top_k: Number(el("ret-topk").value),
    model_filter: el("ret-model-filter").checked, rerank: el("ret-rerank").checked };
}

async function runRetrievalLab(event) {
  event.preventDefault();
  const question = el("ret-question").value.trim();
  const indexVersion = el("ret-index").value;
  if (!question || !indexVersion) {
    setStatus("ret-status", "질문과 인덱스 버전을 확인하세요.", "error");
    return;
  }
  setStatus("ret-status", "검색을 실행하는 중입니다...", "loading");
  try {
    const cfg = structuredClone(state.defaultConfig || await apiRequest("/config/default"));
    const quick = currentSearchSetting();
    const res = await apiRequest("/labs/retrieval", {
      method: "POST",
      sendOpenAI: true,
      body: { question, index_version: indexVersion, config: cfg, quick, generate: false },
    });
    el("ret-result").hidden = false;
    el("ret-meta").textContent = `${(res.retrieval || []).length}건 · ${fmtMs(res.total_ms)}`;
    el("ret-meta").setAttribute("data-tip", `Trace ${res.trace_id}`);
    const retHits = res.retrieval || [];
    const retMax = Math.max(0, ...retHits.map((hh) => Number(hh.score) || 0));
    el("ret-list").replaceChildren(...retHits.map((hh) => hitRow(hh, retMax, mixedMethods(retHits), res.index_version || indexVersion)));
    setStatus("ret-status");
  } catch (err) {
    setStatus("ret-status", err.message, "error");
  }
}

const STAGE_SETTING_LABELS = { parse: "파싱", chunking: "청킹", embed: "임베딩", retrieval: "검색", answer: "답변",
  query: "질문 처리", query_embedding: "질문 임베딩", dense: "벡터 검색", bm25: "BM25 검색", fusion: "결과 합치기",
  rerank: "재정렬", context: "문맥 구성", prompt: "프롬프트 작성", generation: "답변 생성", validation: "인용 검증" };
const STAGE_SETTING_STATUS = { parse: "pdf-status", chunking: "chunk-status", embed: "embed-status", retrieval: "ret-status", answer: "pg-status" };
const STAGE_SETTING_ROUTES = { parse: "#lab?tab=pdf", chunking: "#lab?tab=chunking", embed: "#lab?tab=embedding",
  retrieval: "#lab?tab=retrieval", answer: "#playground" };

function stageSettingSummary(stage, config) {
  if (stage === "chunking") return partSummary("chunking", { chunking: config });
  if (stage === "retrieval") return `${methodLabel(config.method)} · Top-K ${config.top_k}${config.rerank ? " · 재정렬" : ""}`;
  if (stage === "answer") return [stepShort("generate", config.generation), stepShort("context", config.context), stepShort("prompt", config.prompt)].join(" · ");
  if (stage === "query_embedding") return [config.use_model_prefix ? "모델 접두어 사용" : "모델 접두어 제외",
    config.prefix ? `앞에 ‘${config.prefix}’` : null, config.suffix ? `뒤에 ‘${config.suffix}’` : null].filter(Boolean).join(" · ");
  if (stage === "query" || stage === "validation") {
    return (config.steps || []).map((step) => stepShort(stage === "query" ? "query" : "validate", step)).join(" → ") || "사용 안 함";
  }
  if (stage === "dense" || stage === "bm25") return stepShort("retrieve", config.step);
  if (stage === "rerank") return stepShort("post", config.step);
  if (stage === "fusion") return `${stepShort("fuse", config.step)} · 상위 ${config.top_k}개`;
  if (stage === "generation") return stepShort("generate", config);
  return stepShort(stage, config);
}

function openNamedStageSetting(stage, config) {
  state.stageSetting = { stage, config };
  el("stage-save-title").textContent = `${STAGE_SETTING_LABELS[stage]} 설정 저장`;
  el("stage-save-summary").textContent = stageSettingSummary(stage, config);
  el("stage-save-name").value = "";
  setStatus("stage-save-status");
  openModal("stage-save-panel", "stage-save-name");
}

function openStageSetting(stage) {
  try {
    let config;
    if (stage === "parse") {
      config = { op: el("pdf-parser").value, params: { strip_breadcrumb: el("pdf-strip-bc").checked,
        extract_tables: el("pdf-extract-tables").checked, extract_images: el("pdf-extract-images").checked } };
    } else if (stage === "chunking") {
      config = state.chunkEditor?.get().chunking;
      if (!config) throw new Error("청킹 설정이 로드될 때까지 기다려 주세요.");
    } else if (stage === "embed") {
      const { provider, ...params } = currentEmbedding();
      config = { op: provider, params };
    } else if (stage === "answer") {
      const cfg = state.pgConfig || state.defaultConfig;
      if (!cfg) throw new Error("답변 설정이 로드될 때까지 기다려 주세요.");
      if (!el("pg-ctx-topk").reportValidity()) return;
      config = playgroundAnswerSetting(cfg);
    } else {
      if (!el("ret-topk").reportValidity()) return;
      config = currentSearchSetting();
    }
    openNamedStageSetting(stage, config);
  } catch (err) {
    setStatus(STAGE_SETTING_STATUS[stage], err.message, "error");
  }
}

async function saveStageSetting(event) {
  event.preventDefault();
  if (!state.stageSetting) return;
  const { stage, config } = state.stageSetting;
  await withBusyButton(el("stage-save-submit"), async () => {
    const setting = await apiRequest("/stage-settings", { method: "POST", body: { stage, config, name: el("stage-save-name").value } });
    closeModal("stage-save-panel");
    showToast(`‘${setting.name}’ 설정을 저장했습니다.`);
    document.dispatchEvent(new CustomEvent("stage-setting-saved", { detail: setting }));
  }, "stage-save-status");
}

/* ============================================================================
 * 4. TRACE & RUN COMPARISON (GET /api/traces, /api/runs, /api/runs/{id})
 * ========================================================================== */
function switchTraceTab(tab) {
  for (const btn of document.querySelectorAll("[data-trace-tab]")) {
    btn.setAttribute("aria-selected", String(btn.dataset.traceTab === tab));
  }
  el("trace-tab-stages").hidden = tab !== "stages";
  el("trace-tab-compare").hidden = tab !== "compare";
  setRouteParams({ tab: tab === "compare" ? "compare" : null });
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

/* ---------------- 실행 비교: 검색 콤보박스 ----------------
 * 입력하면 서버에서 질문으로 찾고(20건씩, 더 보기), 화살표·Enter·Esc로 고른다. */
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
  setStatus("trace-detail-status", "단계 Trace를 불러오는 중입니다...", "loading");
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
    el("trace-detail-meta").textContent = `${stages.length}단계 · 전체 ${fmtMs(wall)} · ${fmtTime(stages[0].start_time)}${cacheText} · 단계를 누르면 입출력이 열립니다`;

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

/* ---------------- Trace 파이프라인 그래프 ----------------
 * 정해진 흐름 위에 이번 Trace의 단계를 얹는다. 쓰지 않은 단계는 점선으로 남겨,
 * 어떤 Trace든 같은 모양으로 비교할 수 있게 한다. */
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

/* ---------------- Trace 단계 상세: 실제 내용 보기 ----------------
 * 입력·출력이 크면 Tracer 가 산출물 파일로 빼 두므로({"artifact": 경로}), 자동으로 불러와 펼친다.
 * 단계 성격에 맞게(프롬프트 메시지·답변·청크 카드) 보여 주고, 원시 JSON 은 접어 둔다. */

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
      iv ? `인덱스 ${indexLabel(iv)}` : "", expanded ? "확장된 결과는 '원래 결과'에 확장 전 청크가 있습니다" : "", "카드를 누르면 본문을 펼칩니다",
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
        h("summary", { text: `LLM에 들어간 프롬프트 (${messages.length}개 메시지)${inp.messages ? "" : " · 프롬프트 단계 기록에서 가져옴"}` }),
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
  box.replaceChildren(...(shown.length ? shown : [h("p", { class: "small faint", text: "이 단계에는 따로 보여 줄 내용이 없습니다. 아래 원시 데이터를 확인하세요." })]));
}

async function loadRunComparison() {
  const idA = el("cmp-run-a").value;
  const idB = el("cmp-run-b").value;
  if (!idA || !idB) {
    setStatus("cmp-status", "비교할 두 실행을 선택하세요.", "error");
    return;
  }
  setStatus("cmp-status", "두 실행 상세 데이터를 불러오는 중입니다...", "loading");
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
      h("th", { text: f.label, "data-tip": f.hidden ? "보이는 항목 말고도 설정이 다릅니다. 각 실행의 Trace에서 설정 스냅샷을 확인하세요." : null }),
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

/* ============================================================================
 * 5. EXPERIMENTS (GET/POST /api/experiments, /api/datasets, /api/jobs, judgements)
 * ========================================================================== */
async function refreshExperiments() {
  try {
    const { params } = parseHash();
    const [exps, jobs] = await Promise.all([
      apiRequest("/experiments?compact=true"),
      apiRequest("/jobs?limit=20"),
      ensureIndexes(),
    ]);
    state.experiments = exps;
    if (params.get("exp") && exps.some((e) => e.experiment_id === params.get("exp"))) state.selectedExpId = params.get("exp");
    if (params.has("q")) el("exp-search").value = params.get("q");
    if (["recent", "hit5", "name"].includes(params.get("sort"))) el("exp-sort").value = params.get("sort");

    const usedDatasets = [...new Set(exps.map((e) => e.dataset_name))].sort();
    const dsPrev = params.get("ds") ?? el("exp-dataset-filter").value;
    el("exp-dataset-filter").replaceChildren(h("option", { value: "", text: "모든 데이터셋" }), ...usedDatasets.map((d) => h("option", { value: d, text: d })));
    el("exp-dataset-filter").value = usedDatasets.includes(dsPrev) ? dsPrev : "";
    renderExperimentList();

    el("exp-jobs-list").replaceChildren(...jobs.slice(0, 8).map((j) => jobRow(j)));

    if (exps.length) {
      const visible = filteredExperiments();
      const target = state.selectedExpId && exps.some((e) => e.experiment_id === state.selectedExpId)
        ? state.selectedExpId
        : (visible[0] || exps[0]).experiment_id;
      populateExperimentCompare(target, params.get("cmp"));
      await openExperimentDetail(target);
    }
    setStatus("exp-status", exps.length ? "" : "실험이 아직 없습니다. 새 비교 실험에서 저장한 설정을 고르세요.");
  } catch (err) {
    setStatus("exp-status", err.message, "error");
  }
}

function filteredExperiments() {
  const q = el("exp-search").value.trim().toLowerCase();
  const ds = el("exp-dataset-filter").value;
  const sort = el("exp-sort").value;
  let list = state.experiments.filter((e) => (!ds || e.dataset_name === ds)
    && (!q || [e.name, e.owner, e.dataset_name, e.purpose, e.hypothesis].some((v) => String(v || "").toLowerCase().includes(q))));
  if (sort === "hit5") list = [...list].sort((a, b) => (b.summary?.["hit@5"] ?? -1) - (a.summary?.["hit@5"] ?? -1));
  else if (sort === "name") list = [...list].sort((a, b) => a.name.localeCompare(b.name, "ko") || String(b.created_at).localeCompare(String(a.created_at)));
  return list;
}

const EXP_PAGE_SIZE = 50;

/** 실험 목록. 50개씩 보여 주고, 고른 실험은 범위 밖이어도 보이게 한다 */
function renderExperimentList({ keepLimit = false } = {}) {
  const list = filteredExperiments();
  if (!keepLimit) state.expListLimit = EXP_PAGE_SIZE;
  const selIdx = list.findIndex((e) => e.experiment_id === state.selectedExpId);
  if (selIdx >= state.expListLimit) state.expListLimit = Math.ceil((selIdx + 1) / EXP_PAGE_SIZE) * EXP_PAGE_SIZE;
  const shown = list.slice(0, state.expListLimit);
  const items = shown.map((e) => {
    const hit5 = e.summary?.["hit@5"];
    return {
      key: e.experiment_id,
      label: e.name,
      error: e.status === "failed",
      meta: [fmtTime(e.created_at), e.dataset_name, e.owner, e.status === "done" ? null : statusLabel(e.status)].filter(Boolean).join(" · "),
      bar: hit5 == null ? null : { pct: hit5 * 100, text: fmtRatio(hit5), tip: `Hit@5 ${fmtRatio(hit5)}` },
    };
  });
  renderSelectableList("exp-list", items, state.selectedExpId, async (id) => {
    populateExperimentCompare(id, el("exp-compare-select").value);
    await openExperimentDetail(id);
    revealCompactDetail("exp-detail-title");
  });
  const total = state.experiments.length;
  el("exp-list-count").textContent = (list.length === total ? `${total.toLocaleString("ko")}개` : `${total.toLocaleString("ko")}개 중 ${list.length.toLocaleString("ko")}개`)
    + (shown.length < list.length ? ` · ${shown.length.toLocaleString("ko")}개 표시` : "");
  if (!list.length && total) el("exp-list-count").textContent += " · 조건에 맞는 실험이 없습니다";
  el("exp-more").hidden = shown.length >= list.length;
  el("exp-more").textContent = `더 보기 (${(list.length - shown.length).toLocaleString("ko")}개 남음)`;
  setRouteParams({ q: el("exp-search").value.trim(), ds: el("exp-dataset-filter").value, sort: el("exp-sort").value === "recent" ? null : el("exp-sort").value });
}

/** 비교 대상: 같은 데이터셋끼리만 지표를 바로 비교할 수 있어 맨 위에 모은다 */
function populateExperimentCompare(baseId, keep = "") {
  const base = state.experiments.find((e) => e.experiment_id === baseId);
  const label = (e) => `${e.name} · ${fmtTime(e.created_at)}${e.summary?.["hit@5"] != null ? ` · Hit@5 ${fmtRatio(e.summary["hit@5"])}` : ""}${e.status === "done" ? "" : ` [${statusLabel(e.status)}]`}`;
  const others = state.experiments.filter((e) => e.experiment_id !== baseId);
  const same = others.filter((e) => base && e.dataset_name === base.dataset_name);
  const diff = others.filter((e) => !base || e.dataset_name !== base.dataset_name);
  const opt = (e) => h("option", { value: e.experiment_id, title: e.experiment_id, text: label(e) });
  el("exp-compare-select").replaceChildren(
    h("option", { value: "", text: "없음" }),
    ...(same.length ? [h("optgroup", { label: `같은 데이터셋 (${base.dataset_name})` }, ...same.map(opt))] : []),
    ...(diff.length ? [h("optgroup", { label: "다른 데이터셋" }, ...diff.map(opt))] : []),
  );
  const desired = others.some((e) => e.experiment_id === keep) ? keep : base?.notes?.comparison?.peer;
  if (desired) el("exp-compare-select").value = desired;
}

function jobRow(j) {
  const prog = jobProgress(j.progress);
  return makeRow({
    title: JOB_KIND_LABELS[j.kind] || j.kind,
    tip: j.job_id,
    status: j.status,
    statusClass: j.status === "done" ? "tag-ok" : (j.status === "failed" ? "tag-err" : "tag-warn"),
    meta: [fmtTime(j.created_at), j.error || (prog && j.status === "running" ? `${prog.done}/${prog.total}` : j.progress)].filter(Boolean).join(" · "),
    bar: prog && j.status === "running" ? { pct: prog.done / prog.total * 100, tip: `${prog.done}/${prog.total} 진행` } : null,
  });
}

/** "[1/1] 2/6 smoke-02" 같은 진행 문구에서 마지막 x/y를 읽는다 */
function jobProgress(text) {
  const all = [...String(text || "").matchAll(/(\d+)\s*\/\s*(\d+)/g)];
  if (!all.length) return null;
  const [, done, total] = all[all.length - 1];
  return Number(total) > 0 ? { done: Number(done), total: Number(total) } : null;
}

const QUALITY_METRICS = [
  ["hit@1", "Hit@1"], ["hit@3", "Hit@3"], ["hit@5", "Hit@5"], ["hit@10", "Hit@10"],
  ["recall@5", "Recall@5"], ["recall@10", "Recall@10"],
  ["mrr@10", "MRR@10"], ["ndcg@5", "nDCG@5"],
  ["citation_valid_rate", "인용 유효율"], ["answer_accuracy", "답변 정확도"],
  ["unsupported_answer_rate", "근거 없는 답변", true],
];
const LATENCY_METRICS = [["latency_p50_ms", "p50"], ["latency_avg_ms", "평균"], ["latency_p95_ms", "p95"]];

function deltaSpan(a, b, lowerBetter = false, fmt = fmtRatio) {
  if (a == null || b == null) return h("span", { class: "faint", text: fmt(b) });
  const d = Number(b) - Number(a);
  const better = lowerBetter ? d < 0 : d > 0;
  const cls = Math.abs(d) < 1e-9 ? "faint" : (better ? "delta-up" : "delta-down");
  return h("span", { class: cls, text: `${fmt(b)} ${d > 0 ? "▲" : (d < 0 ? "▼" : "")}` });
}

function renderExperimentSummary(exp, cmp) {
  const parent = state.experiments.find((e) => e.experiment_id === exp.parent_experiment_id);
  const changes = changedFieldLines(exp.changed_fields);
  const facts = [
    ["상태", statusLabel(exp.status)], ["데이터셋", exp.dataset_name], ["담당자", exp.owner],
    ["문항", exp.summary?.n_questions], ["오류", exp.summary?.n_errors ? exp.summary.n_errors : null],
  ];
  const settings = exp.notes?.comparison?.settings;
  if (settings) facts.push(["저장한 설정", Object.entries(settings).map(([stage, name]) => `${STAGE_SETTING_LABELS[stage]} ${name}`).join(" · ")]);
  // 인덱스는 여러 개일 때만 의미가 있다
  if (manyIndexes()) facts.push(["인덱스", indexLabel(exp.index_version), exp.index_version]);
  if (parent) facts.push(["기준 실험", `${parent.name} · ${fmtTime(parent.created_at)}`, parent.experiment_id]);
  if (changes.length) facts.push(["바뀐 설정", changes.join("\n")]);
  if (exp.purpose) facts.push(["목적", exp.purpose]);
  if (exp.hypothesis) facts.push(["가설", exp.hypothesis]);
  const notices = [];
  if (cmp && cmp.index_version !== exp.index_version) {
    notices.push(`두 실험의 인덱스가 다릅니다: ${indexLabel(exp.index_version)} / ${indexLabel(cmp.index_version)}`);
  }
  if (cmp && cmp.dataset_name !== exp.dataset_name) {
    notices.push(`두 실험의 데이터셋이 다릅니다: ${exp.dataset_name} / ${cmp.dataset_name}`);
  }
  el("exp-facts").replaceChildren(
    ...facts.filter(([, v]) => v !== undefined && v !== null && v !== "")
      .map(([k, v, tip]) => h("div", { class: k === "바뀐 설정" ? "fact-wide" : null },
        h("dt", { text: k }),
        h("dd", { class: typeof v === "number" ? "mono" : "", text: String(v), "data-tip": tip || null }))),
    ...notices.map((n) => h("p", { class: "notice fact-wide", text: n })));

  const A = exp.summary || {};
  const B = cmp?.summary || null;
  el("exp-legend").replaceChildren(...(B
    ? [h("span", {}, h("i"), exp.name), h("span", {}, h("i", { class: "b" }), cmp.name)]
    : []));

  const quality = QUALITY_METRICS.filter(([k]) => A[k] != null || (B && B[k] != null));
  el("exp-metrics").replaceChildren(...(quality.length ? quality.map(([k, label, lowerBetter]) => (B
    ? pairBar({ label, a: A[k], b: B[k], max: 1, extra: deltaSpan(A[k], B[k], lowerBetter),
      tip: `${label}${lowerBetter ? " (낮을수록 좋음)" : ""}\n${exp.name}: ${fmtRatio(A[k])}\n${cmp.name}: ${fmtRatio(B[k])}` })
    : hbar({ label, value: A[k] ?? 0, max: 1, text: fmtRatio(A[k]), tip: `${label}${lowerBetter ? " (낮을수록 좋음)" : ""}: ${fmtRatio(A[k])}` })))
    : [h("div", { class: "chart-empty", text: "아직 지표가 없습니다. 실험이 끝나면 채워집니다." })]));

  const lat = LATENCY_METRICS.filter(([k]) => A[k] != null || (B && B[k] != null));
  const latMax = Math.max(1, ...lat.flatMap(([k]) => [A[k] || 0, B?.[k] || 0]));
  el("exp-latency").replaceChildren(...(lat.length ? lat.map(([k, label]) => (B
    ? pairBar({ label, a: A[k], b: B[k], max: latMax, fmt: fmtShort, extra: deltaSpan(A[k], B[k], true, fmtShort) })
    : hbar({ label, value: A[k], max: latMax, text: fmtShort(A[k]), tip: `${label} ${fmtMs(A[k])}` })))
    : [h("div", { class: "chart-empty", text: "기록 없음" })]));
  renderExperimentCache(exp, cmp);
}

/** 실험 요약의 단계별 캐시 적중률·아낀 시간. 지연 시간에 캐시가 섞였는지 알려 준다 */
function renderExperimentCache(exp, cmp) {
  const box = el("exp-cache-summary");
  const A = exp.summary || {};
  if (A.cache === undefined && A.cache_enabled === undefined) {
    box.hidden = true;
    return;
  }
  const stages = Object.entries(A.cache || {});
  const hits = stages.reduce((sum, [, c]) => sum + c.hits, 0);
  const saved = stages.reduce((sum, [, c]) => sum + (c.saved_ms || 0), 0);
  const cost = stages.reduce((sum, [, c]) => sum + (c.saved_cost || 0), 0);
  const describe = (summary) => (summary?.cache_enabled === false ? "캐시 끔"
    : `적중 ${Object.values(summary?.cache || {}).reduce((n, c) => n + c.hits, 0)}건`);
  box.replaceChildren(
    h("div", { class: "block-head" },
      h("h3", { text: "캐시" }),
      h("span", { class: "small faint", text: A.cache_enabled === false ? "캐시를 끄고 실행 (순수 실행 시간)"
        : `적중 ${hits}건 · 약 ${fmtShort(saved)} 절약${cost ? ` · $${cost.toFixed(4)} 절약` : ""}${cmp ? ` · 비교 실험: ${describe(cmp.summary)}` : ""}` })),
    ...(stages.length ? [h("div", { class: "hbars" }, ...stages.map(([name, c]) => hbar({
      label: stageLabel(name), value: c.hit_rate || 0, max: 1, text: `${c.hits}/${c.lookups}`,
      tip: `${stageLabel(name)} 캐시 적중률 ${Math.round((c.hit_rate || 0) * 100)}%\n약 ${fmtMs(c.saved_ms)} 절약`,
    })))] : []),
    ...(hits ? [h("p", { class: "notice", text: "이 실험의 지연 시간에는 캐시 적중이 섞여 있습니다. 순수 지연 시간을 비교하려면 캐시를 끄고(--no-cache 또는 '캐시 사용' 해제) 다시 실행하세요." })] : []),
  );
  box.hidden = false;
}

function openExperimentDetail(expId) {
  return whileLoading(el("exp-detail-title").closest(".detail-pane"), () => openExperimentDetailNow(expId));
}

async function openExperimentDetailNow(expId) {
  state.selectedExpId = expId;
  markListSelected("exp-list", expId);
  setStatus("exp-detail-status", "불러오는 중", "loading");
  try {
    const data = await apiRequest(`/experiments/${encodeURIComponent(expId)}`);
    const exp = data.experiment;
    const results = data.results || [];
    const cmpId = el("exp-compare-select").value;
    const cmpData = cmpId && cmpId !== expId ? await apiRequest(`/experiments/${encodeURIComponent(cmpId)}`) : null;
    const cmp = cmpData?.experiment;
    if (expId !== state.selectedExpId) return;
    el("exp-detail-title").textContent = exp.name;
    el("exp-detail-meta").textContent = fmtTime(exp.created_at);
    el("exp-detail-title").setAttribute("data-tip", exp.experiment_id);
    el("exp-summary-grid").hidden = false;
    renderExperimentSummary(exp, cmp);

    const isPaired = exp.notes?.comparison?.peer === cmp?.experiment_id && Boolean(cmp);
    renderPairedAnswers(isPaired ? (exp.notes.comparison.position === 0 ? [data, cmpData] : [cmpData, data]) : null);
    el("exp-results-wrap").hidden = isPaired || results.length === 0;
    if (state.resultsFor !== expId) {
      state.resultsFor = expId;
      state.resultLimit = RESULT_PAGE_SIZE;
    }
    state.expResults = results.map((r, i) => ({ ...r, idx: i + 1 }));
    renderExpResults(expId);
    setRouteParams({ exp: expId, cmp: el("exp-compare-select").value });
    setStatus("exp-detail-status");
  } catch (err) {
    setStatus("exp-detail-status", err.message, "error");
  }
}

let directComparisonTimer;

function renderPairedAnswers(pair) {
  clearTimeout(directComparisonTimer);
  el("exp-paired-answers").hidden = !pair;
  if (!pair) return;
  const [a, b] = pair;
  const comparison = a.experiment.notes.comparison;
  el("exp-paired-status").textContent = pair.map(({ experiment }, i) => {
    const provider = experiment.notes.comparison.provider;
    return `${i === 0 ? "A" : "B"} ${statusLabel(experiment.status)} (${provider === "mock" ? "Mock 테스트 답변" : opLabel("generate", provider)})`;
  }).join(" · ");
  const active = pair.some(({ experiment }) => ["created", "queued", "running"].includes(experiment.status));
  const resume = el("exp-continue-comparison");
  resume.hidden = !comparison.browser_key || pair.some(({ experiment }) => experiment.status === "running")
    || !pair.some(({ experiment }) => experiment.status === "created");
  resume.onclick = () => withBusyButton(resume, async () => {
    await apiRequest(`/experiments/${encodeURIComponent(a.experiment.experiment_id)}/continue-comparison`, { method: "POST", sendOpenAI: true });
    await refreshExperiments();
  }, "exp-detail-status");
  const resultsByQuestion = pair.map(({ results }) => new Map(results.map((result) => [result.question_id, result])));
  el("exp-paired-questions").replaceChildren(...a.experiment.notes.questions.map((question, i) => {
    const results = resultsByQuestion.map((rows) => rows.get(`q${i + 1}`));
    const finished = results.every(Boolean) || !active;
    return makeRow({ rank: i + 1, title: question,
      aside: h("button", { class: "btn btn-sm", type: "button", disabled: !finished, "aria-haspopup": "dialog",
        text: finished ? "답변 나란히 보기" : "실행 대기", onclick: () => openPairedAnswer(question, pair, results) }) });
  }));
  if (comparison.browser_key && active) directComparisonTimer = setTimeout(() => {
    if (parseHash().view === "experiments") refreshExperiments();
  }, 3500);
}

function openPairedAnswer(question, pair, results) {
  el("paired-answer-question").textContent = question;
  el("paired-answer-columns").replaceChildren(...pair.map(({ experiment }, i) => {
    const result = results[i];
    const settings = experiment.notes.comparison.settings;
    return h("section", { class: "block" },
      h("h3", { text: `${i === 0 ? "A" : "B"} · ${settings.chunking}` }),
      h("p", { class: "small faint", text: [settings.parse, settings.embed, settings.retrieval, settings.answer].filter(Boolean).join(" · ") }),
      h("p", { class: "comparison-answer", text: result?.answer || result?.error || experiment.error || "답변 기록이 없습니다." }),
      h("h4", { class: "sub-label", text: "검색 순위와 출처" }),
      h("ol", { class: "rows" }, ...(result?.retrieved || []).map((source) => h("li", { class: "actions" },
        h("span", { class: "small", text: `${source.rank}위 · ${source.source_file}` }),
        source.pdf_pages?.[0] ? pdfLink(source.source_file, source.pdf_pages[0]) : null))),
      result?.run_id ? artifactLink(`runs/${result.run_id}.json`, "실행 산출물 보기") : null);
  }));
  openModal("paired-answer-preview", "paired-answer-close");
}

const RESULT_PAGE_SIZE = 100;
const JUDGE_ORDER = { true: 0, false: 1, null: 2 };

function resultMatches(r, filter) {
  if (filter === "miss") return r.first_gold_rank == null || r.first_gold_rank > 10;
  if (filter === "citation") return r.validation_status && r.validation_status !== "valid";
  if (filter === "unjudged") return r.answer_correct === null || r.answer_correct === undefined;
  if (filter === "wrong") return r.answer_correct === false;
  if (filter === "right") return r.answer_correct === true;
  return true;
}

function renderExpResults(expId) {
  const filter = el("exp-result-filter").value;
  const { key, dir } = state.resultSort || { key: "idx", dir: 1 };
  const val = (r) => ({
    idx: r.idx,
    rank: r.first_gold_rank ?? 99,
    latency: Number(r.latency_ms) || 0,
    validation: r.validation_status === "valid" ? 0 : (r.validation_status ? 1 : 2),
    judge: JUDGE_ORDER[String(r.answer_correct ?? null)],
  })[key];
  const rows = state.expResults.filter((r) => resultMatches(r, filter)).sort((a, b) => (val(a) - val(b)) * dir || a.idx - b.idx);
  const shown = rows.slice(0, state.resultLimit || RESULT_PAGE_SIZE);
  const latMax = Math.max(1, ...state.expResults.map((r) => Number(r.latency_ms) || 0));
  el("exp-results-tbody").replaceChildren(...(shown.length ? shown.map((r) => {
    const valCls = r.validation_status === "valid" ? "tag-ok" : (r.validation_status === "no_citation" ? "tag-warn" : (r.validation_status ? "tag-err" : ""));
    const judge = h("div", { class: "judge-group", role: "group", "aria-label": "답변 판정" },
      makeJudgeBtn(expId, r, true, "정답", "active-ok"),
      makeJudgeBtn(expId, r, false, "오답", "active-bad"),
      makeJudgeBtn(expId, r, null, "미판정", "active-none"));
    return h("tr", {},
      h("td", { class: "num faint", text: String(r.idx), "data-tip": r.question_id }),
      h("td", {}, h("a", { href: `#traces?trace=${encodeURIComponent(r.trace_id || "")}&source=all`, text: r.question, "data-tip": "Trace 열기" })),
      h("td", {}, rankStrip(r.first_gold_rank)),
      h("td", {}, r.validation_status ? makeTag(statusLabel(r.validation_status), valCls) : "-"),
      h("td", {}, h("span", { class: "lat-cell", "data-tip": fmtMs(r.latency_ms) },
        h("span", { class: "track" }, h("span", { class: "fill", style: `width:${(Number(r.latency_ms) || 0) / latMax * 100}%` })),
        h("span", { class: "mono small", text: fmtShort(r.latency_ms) }))),
      h("td", {}, judge));
  }) : [h("tr", {}, h("td", { colspan: 6, class: "empty", text: "조건에 맞는 문항이 없습니다." }))]));
  el("exp-result-count").textContent = filter ? `${state.expResults.length}개 중 ${rows.length}개` : `${rows.length}개`;
  el("exp-results-more").hidden = rows.length <= shown.length;
  el("exp-results-more").textContent = `더 보기 (${(rows.length - shown.length).toLocaleString("ko")}개 남음)`;
  for (const th of document.querySelectorAll(".results-table th")) {
    const btn = th.querySelector(".sort-btn");
    if (!btn) continue;
    if (btn.dataset.sort === key) th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending");
    else th.removeAttribute("aria-sort");
  }
}

function makeJudgeBtn(expId, result, correct, label, activeCls) {
  const current = result.answer_correct ?? null;
  const active = current === correct;
  const btn = h("button", { type: "button", class: `judge-btn ${active ? activeCls : ""}`.trim(), "aria-pressed": String(active), text: label });
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      await apiRequest(`/experiments/${encodeURIComponent(expId)}/judgements`, {
        method: "POST",
        body: { run_id: result.run_id, correct },
      });
      await openExperimentDetailNow(expId);
    } catch (err) {
      setStatus("exp-detail-status", err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });
  return btn;
}

function positionComparisonSettingOptions() {
  const dialog = el("exp-comparison-panel");
  if (!dialog.open) return;
  const input = dialog.querySelector('.comparison-setting-input [aria-expanded="true"]');
  if (!input) return;
  const list = el(input.getAttribute("aria-controls"));
  const { top, bottom } = input.getBoundingClientRect();
  const viewport = window.visualViewport;
  const viewportTop = viewport?.offsetTop ?? 0;
  const viewportBottom = viewportTop + (viewport?.height ?? window.innerHeight);
  const headerBottom = dialog.querySelector(".modal-head").getBoundingClientRect().bottom;
  const footerTop = dialog.querySelector(".modal-foot").getBoundingClientRect().top;
  const dialogBottom = dialog.getBoundingClientRect().bottom;
  const above = top - Math.max(headerBottom, viewportTop) - 4;
  const below = Math.min(dialogBottom, footerTop, viewportBottom) - bottom - 4;
  const opensAbove = below < 156 && above > below;
  list.classList.toggle("opens-above", opensAbove);
  list.style.setProperty("--options-space", `${Math.max(0, Math.floor(opensAbove ? above : below))}px`);
}

function comparisonSettingPicker(id, label, arm, choices, previous, onChoose = null) {
  const selected = h("input", { type: "hidden", id, value: choices.find((choice) => choice.value === previous)?.value ?? choices[0].value });
  const inputId = `${id}-search`;
  const listId = `${id}-options`;
  const ariaLabel = label ? `${arm} ${label} 설정` : arm;
  const input = h("input", { id: inputId, type: "text", role: "combobox", "aria-label": ariaLabel,
    "aria-controls": listId, "aria-expanded": "false", "aria-autocomplete": "list",
    placeholder: "설정 이름 검색", autocomplete: "off", spellcheck: "false" });
  const list = h("ul", { id: listId, class: "combo-list comparison-setting-options", role: "listbox", "aria-label": ariaLabel, hidden: true });
  let matches = [];
  let active = -1;

  function setActive(index) {
    list.children[active]?.classList.remove("combo-active");
    active = index;
    const option = matches[active] && list.children[active];
    if (!option) {
      input.removeAttribute("aria-activedescendant");
      return;
    }
    option.classList.add("combo-active");
    input.setAttribute("aria-activedescendant", option.id);
    if (option.offsetTop < list.scrollTop) list.scrollTop = option.offsetTop;
    if (option.offsetTop + option.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = option.offsetTop + option.offsetHeight - list.clientHeight;
    }
  }

  function search() {
    const query = input.value.trim().normalize().toLocaleLowerCase("ko");
    matches = choices.filter((choice) => choice.name.normalize().toLocaleLowerCase("ko").includes(query));
    list.replaceChildren(...matches.map((choice, index) => h("li", {
      id: `${listId}-${index}`, role: "option", class: "combo-opt", "data-index": index,
      "aria-selected": String(choice.value === selected.value), title: choice.summary, text: choice.name,
    })));
    if (!matches.length) list.append(h("li", { class: "combo-empty", role: "presentation", text: "검색 결과가 없습니다." }));
    list.hidden = false;
    list.scrollTop = 0;
    input.setAttribute("aria-expanded", "true");
    positionComparisonSettingOptions();
    setActive(matches.length ? Math.max(0, matches.findIndex((choice) => choice.value === selected.value)) : -1);
  }

  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    input.value = choices.find((choice) => choice.value === selected.value).name;
  }

  function open() {
    if (!list.hidden) return;
    input.value = "";
    search();
  }

  function choose(index) {
    if (matches[index]) {
      selected.value = matches[index].value;
      close();
      onChoose?.(selected.value);
    }
  }

  input.addEventListener("focus", open);
  input.addEventListener("click", open);
  input.addEventListener("input", search);
  input.addEventListener("blur", close);
  input.addEventListener("keydown", (event) => {
    if (event.isComposing || event.keyCode === 229) return;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp":
        event.preventDefault();
        if (list.hidden) open();
        else setActive(Math.max(0, Math.min(matches.length - 1, active + (event.key === "ArrowDown" ? 1 : -1))));
        break;
      case "Enter":
        event.preventDefault();
        if (list.hidden) open();
        else choose(active);
        break;
      case "Escape":
        if (list.hidden) break;
        event.preventDefault();
        close();
        break;
    }
  });
  list.addEventListener("mousedown", (event) => event.preventDefault());
  list.addEventListener("click", (event) => {
    const option = event.target.closest("[role=option]");
    if (option) choose(Number(option.dataset.index));
  });
  close();
  return h("div", { class: "field comparison-setting-picker" },
    h("label", { for: inputId, text: arm }), selected, h("div", { class: "comparison-setting-input" }, input, list));
}

async function prepareComparisonForm() {
  const [{ settings }] = await Promise.all([apiRequest("/stage-settings"), ensureOperators()]);
  const container = el("exp-comparison-settings");
  const previous = new Map(Array.from(container.querySelectorAll('input[type="hidden"]'), (input) => [input.id, input.value]));
  const visible = Object.entries(STAGE_SETTING_LABELS)
    .filter(([stage]) => stage in STAGE_SETTING_ROUTES || settings.some((item) => item.stage === stage));
  container.replaceChildren(...visible.map(([stage, label]) => {
    const saved = settings.filter((item) => item.stage === stage);
    const options = [
      { value: "default", name: stage === "answer" ? "Mock 테스트 답변" : "팀 기본 설정" },
      ...saved.map((item) => ({ value: item.setting_id, name: item.name, summary: stageSettingSummary(stage, item.config) })),
    ];
    const aId = `exp-compare-a-${stage}`;
    const bId = `exp-compare-b-${stage}`;
    return h("section", { class: "comparison-setting-stage" }, h("div", { class: "block-head" },
      h("h3", { class: "sub-label", text: label }),
      !saved.length ? h("a", { class: "small", href: STAGE_SETTING_ROUTES[stage], text: "설정 만들기",
        onclick: () => closeModal("exp-comparison-panel") }) : null),
      h("div", { class: "field-grid" },
        comparisonSettingPicker(aId, label, "기준 A", options, previous.get(aId)),
        comparisonSettingPicker(bId, label, "비교 B", [{ value: "same", name: "A와 같음" }, ...options], previous.get(bId))));
  }));
}

async function submitComparison(event) {
  event.preventDefault();
  const selections = (arm) => Object.fromEntries(Object.keys(STAGE_SETTING_LABELS).flatMap((stage) => {
    const value = el(`exp-compare-${arm}-${stage}`)?.value;
    return !value || value === "same" ? [] : [[stage, value === "default" ? null : value]];
  }));
  const questions = el("exp-comparison-questions").value.split("\n").map((question) => question.trim()).filter(Boolean);
  if (!questions.length) return setStatus("exp-comparison-status", "비교할 질문을 입력하세요.", "error");
  await withBusyButton(el("exp-comparison-submit"), async () => {
    const data = await apiRequest("/experiments/comparison", { method: "POST", sendOpenAI: true,
      body: { name: el("exp-comparison-name").value, questions, a: selections("a"), b: selections("b") } });
    data.job_ids.forEach(watchJob);
    closeModal("exp-comparison-panel");
    el("exp-search").value = "";
    el("exp-dataset-filter").value = "";
    navigate("experiments", { exp: data.experiments[0], cmp: data.experiments[1] });
  }, "exp-comparison-status");
}

/* ============================================================================
 * 6. ARTIFACTS (Preserves full existing behavior + deep-linking)
 * ========================================================================== */
async function refreshArtifacts(forceOpenPath = null) {
  const version = ++state.artifact.listReq;
  ++state.artifact.detailReq;
  const category = el("category").value;
  const search = el("artifact-search").value.trim();
  const params = qs({ category, search, limit: PAGE_SIZE + 1, offset: state.artifact.page * PAGE_SIZE });
  setStatus("artifact-status", "목록을 불러오는 중입니다.", "loading");
  el("artifact-list").replaceChildren();
  el("artifact-pagination").hidden = true;
  try {
    const items = await apiRequest(`/artifacts?${params}`);
    if (version !== state.artifact.listReq) return;
    const visible = items.slice(0, PAGE_SIZE);
    const rows = visible.map((item) => ({
      key: item.path,
      label: item.path,
      meta: `${item.format.toUpperCase()} · ${sizeLabel(item.byte_count)}`,
    }));
    setStatus("artifact-status", visible.length ? "" : "조건에 맞는 산출물이 없습니다.");
    el("artifact-pagination").hidden = state.artifact.page === 0 && items.length <= PAGE_SIZE;
    el("previous-page").disabled = state.artifact.page === 0;
    el("next-page").disabled = items.length <= PAGE_SIZE;
    el("page-number").textContent = `${state.artifact.page + 1} 페이지`;

    if (forceOpenPath) {
      state.artifact.path = forceOpenPath;
    } else if (!visible.some((i) => i.path === state.artifact.path)) {
      state.artifact.path = visible[0]?.path ?? null;
    }
    renderSelectableList("artifact-list", rows, state.artifact.path, async (path) => {
      await openArtifact(path);
      revealCompactDetail("artifact-title");
    });
    if (state.artifact.path) {
      await openArtifact(state.artifact.path, forceOpenPath ? (state.artifact.row || 1) : 1);
      state.artifact.row = 1;
    } else {
      el("artifact-detail").hidden = true;
      setStatus("artifact-detail-status", "목록에서 산출물을 선택하세요.");
    }
  } catch (err) {
    if (version === state.artifact.listReq) setStatus("artifact-status", err.message, "error");
  }
}

function renderSynopsis(data, node = el("artifact-synopsis")) {
  node.replaceChildren();
  if (data && !Array.isArray(data) && typeof data === "object") {
    const lines = [
      ["질문", data.question],
      ["답변", data.final_answer || data.answer || data.generation?.answer],
      ["원문", data.text],
      ["실행 오류", data.error],
    ];
    for (const [label, text] of lines) {
      if (typeof text !== "string" || !text) continue;
      const h = document.createElement("h3");
      h.textContent = label;
      const p = document.createElement("p");
      p.textContent = text;
      node.append(h, p);
    }
  }
  node.hidden = !node.childElementCount;
  return !node.hidden;
}

const artifactPreview = { request: 0, path: null, options: null };

async function openArtifactPreview(path, row = 1, options = {}) {
  const request = ++artifactPreview.request;
  artifactPreview.path = path;
  artifactPreview.options = options;
  el("artifact-preview-title").textContent = options.title || path.split("/").pop();
  el("artifact-preview-path").textContent = path;
  el("artifact-preview-content").replaceChildren();
  el("artifact-preview-row-form").hidden = true;
  el("artifact-preview-download").hidden = true;
  setStatus("artifact-preview-status", "산출물을 불러오는 중입니다.");
  if (!el("artifact-preview").open) openModal("artifact-preview", "artifact-preview-close");
  try {
    const item = options.item || await apiRequest(`/artifacts/item?${qs({ path, row })}`);
    if (request !== artifactPreview.request) return;
    if (item.rows) {
      el("artifact-preview-row").value = row;
      el("artifact-preview-row").max = item.rows;
      el("artifact-preview-count").textContent = `총 ${item.rows.toLocaleString("ko")}행`;
      el("artifact-preview-row-form").hidden = false;
    }
    renderArtifactPreview(item.data, options);
    el("artifact-preview-download").hidden = false;
    setStatus("artifact-preview-status");
  } catch (err) {
    if (request === artifactPreview.request) setStatus("artifact-preview-status", err.message, "error");
  }
}

function renderArtifactPreview(data, options) {
  const content = el("artifact-preview-content");
  const synopsis = h("div", { class: "artifact-preview-summary" });
  const hasSynopsis = renderSynopsis(data, synopsis);
  content.append(synopsis);
  const page = data?.pdf_page ?? data?.pdf_pages?.[0];
  if (data?.source_file && page) {
    content.append(h("div", { class: "actions" }, pdfLink(data.source_file, page, data.text)));
  }
  if (data?.source_file && page && data.images?.length) {
    content.append(h("div", { class: "pdf-extracted-gallery" }, ...figureThumbnails(data.images, data.source_file, page)));
  }
  if (Array.isArray(data?.retrieval)) {
    const hits = data.retrieval;
    const evidence = new Set((data.context || []).map((item) => item.chunk_id));
    const max = Math.max(0, ...hits.map((hit) => hit.score));
    content.append(h("h3", { class: "sub-label", text: `검색 순위 · ${hits.length}개` }));
    if (hits.length) {
      content.append(h("ol", { class: "rows" }, ...hits.map((hit) => {
        const row = hitRow(hit, max, mixedMethods(hits), data.index_version);
        const labels = [options.selected?.has(hit.chunk_id) ? "미리 본 청크" : null,
          evidence.has(hit.chunk_id) ? "문맥에 선택됨" : null].filter(Boolean);
        if (labels.length) row.querySelector(".row-main").prepend(h("div", { class: "actions" }, ...labels.map((label) => makeTag(label, "tag-ok"))));
        return row;
      })));
    }
  }
  if (data?.trace_id && data?.run_id) {
    content.append(h("div", { class: "actions" }, h("a", {
      class: "prov-link", href: `#traces?${qs({ trace: data.trace_id })}`, text: "Trace 상세 화면",
      onclick: (event) => { if (!(event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)) closeModal("artifact-preview"); },
    })));
  }
  const raw = h("pre", { class: "code-box tall", tabindex: 0 });
  const details = h("details", { class: "details-block", open: !hasSynopsis && !Array.isArray(data?.retrieval) },
    h("summary", { text: "원본 데이터" }), raw);
  const renderRaw = () => { if (details.open && !raw.textContent) raw.textContent = JSON.stringify(data, null, 2); };
  details.addEventListener("toggle", renderRaw);
  renderRaw();
  content.append(details);
}

async function downloadArtifact(path, statusId) {
  if (!path) return;
  try {
    const blob = await apiRequest(`/artifacts/download?${qs({ path })}`, { binary: true });
    const url = URL.createObjectURL(blob);
    const link = h("a", { href: url, download: path.split("/").pop() });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  } catch (err) {
    setStatus(statusId, err.message, "error");
  }
}

function openArtifact(path, row = 1) {
  return whileLoading(el("artifact-detail").closest(".detail-pane"), () => openArtifactNow(path, row));
}

async function openArtifactNow(path, row = 1) {
  state.artifact.path = path;
  setRouteParams({ path, row: row > 1 ? row : null });
  const version = ++state.artifact.detailReq;
  markListSelected("artifact-list", path);
  setStatus("artifact-detail-status", "내용을 불러오는 중입니다.", "loading");
  el("artifact-detail").hidden = true;
  try {
    const item = await apiRequest(`/artifacts/item?${qs({ path, row })}`);
    if (version !== state.artifact.detailReq) return;
    el("artifact-title").textContent = item.path;
    el("artifact-meta").textContent = [item.format.toUpperCase(), item.dtype, item.shape?.join(" × ")].filter(Boolean).join(" · ");
    el("artifact-row-form").hidden = !item.rows;
    if (item.rows) {
      el("artifact-row").max = item.rows;
      el("artifact-row").value = row;
      el("artifact-row-count").textContent = `총 ${item.rows.toLocaleString("ko")}행`;
    }
    el("artifact-data").textContent = JSON.stringify(item.data, null, 2);
    const hasProvenance = await renderArtifactProvenance(item, row);
    if (version !== state.artifact.detailReq) return;
    el("artifact-json").open = !renderSynopsis(item.data) && !hasProvenance;
    setStatus("artifact-detail-status");
    el("artifact-detail").hidden = false;
  } catch (err) {
    if (version === state.artifact.detailReq) setStatus("artifact-detail-status", err.message, "error");
  }
}

function vectorSourceFacts(prov) {
  const c = prov.chunk;
  return h("dl", { class: "facts" },
    ...[
      ["벡터 행", `${prov.vector_row} (0부터) · ${prov.dim}차원 · 노름 ${prov.norm}`],
      ["청크", c.chunk_id],
      ["문서", c.source_file],
      ["PDF 쪽", `${c.pdf_pages.join(", ")} (인쇄 ${c.printed_pages.join(", ") || "-"})`],
      ["섹션", c.section_path?.length ? c.section_path.join(" > ") : "-"],
      ["문자 위치", `${c.char_start.toLocaleString("ko")}–${c.char_end.toLocaleString("ko")}`],
      ["적용 모델", `${c.applicable_models?.join(", ") || "전체"} · ${BASIS_LABELS[c.model_scope_basis] || c.model_scope_basis}`],
      ["임베딩", [prov.embed.provider, prov.embed.model].filter(Boolean).join(" · ") || "-"],
    ].map(([k, v]) => h("div", {}, h("dt", { text: k }), h("dd", { text: String(v) }))));
}

/** 벡터 행이나 청크 행을 볼 때: 어느 문서·쪽·위치·텍스트에서 나온 것인지 */
async function renderArtifactProvenance(item, row) {
  const box = el("artifact-provenance");
  box.hidden = true;
  box.replaceChildren();
  const m = /^indexes\/([^/]+)\/(vectors\.npy|chunks\.jsonl|vector_manifest\.jsonl)$/.exec(item.path);
  if (!m) return false;
  const [, iv, file] = m;
  let prov;
  try {
    prov = await apiRequest(`/indexes/${encodeURIComponent(iv)}/vectors/${row - 1}`);
  } catch (err) {
    box.replaceChildren(h("p", { class: "small faint", text: `출처를 찾지 못했습니다: ${err.message}` }));
    box.hidden = false;
    return false;
  }
  const c = prov.chunk;
  const page = c.pdf_pages?.[0];
  box.replaceChildren(
    h("div", { class: "block-head" },
      h("h3", { class: "sub-label", text: file === "vectors.npy" ? "이 벡터의 출처" : "이 청크의 벡터와 출처" }),
      h("span", { class: "prov-links" },
        page ? pdfLink(c.source_file, page, c.text) : null,
        file !== "vectors.npy" ? vectorLink(iv, prov.vector_row) : null,
        file === "vectors.npy" ? artifactLink(`indexes/${iv}/chunks.jsonl`, "청크 보기", 1,
          { title: "색인에 사용한 청크", item: { data: c } }) : null)),
    vectorSourceFacts(prov),
    h("div", { class: "prov-vec" }, h("span", { class: "small faint", text: "벡터 앞 8개 값" }),
      h("span", { class: "mono small", text: prov.head.map((x) => x.toFixed(4)).join("  ") })),
    h("details", { class: "details-block" }, h("summary", { text: "임베딩에 넣은 텍스트" }), h("pre", { class: "code-box", text: prov.search_text })));
  box.hidden = false;
  return true;
}

/* ============================================================================
 * EVENT BINDINGS & INIT
 * ========================================================================== */
function bindEvents() {
  window.addEventListener("hashchange", renderRoute);
  const syncCompactPanels = () => {
    el("pg-settings-panel").open = !compactLayout.matches;
    el("pdf-toc-panel").open = !compactLayout.matches;
  };
  syncCompactPanels();
  compactLayout.addEventListener("change", syncCompactPanels);
  el("pdf-toc-panel").addEventListener("toggle", (event) => {
    if (event.currentTarget.open && pdfView.activeToc >= 0) setActivePdfToc(pdfView.activeToc, true);
  });

  // Auth & Keys
  el("access-button").addEventListener("click", showAccessPanel);
  el("google-logout").addEventListener("click", async () => {
    try {
      await apiRequest("/auth/logout", { method: "POST", binary: true });
      location.reload();
    } catch (err) {
      setStatus("google-auth-status", err.message, "error");
    }
  });
  el("close-access").addEventListener("click", () => closeModal("access"));
  el("openai-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const val = el("openai-key").value.trim();
    if (!val) return;
    openaiApiKey = val;
    sessionStorage.setItem("rag-openai-api-key", openaiApiKey);
    el("openai-key").value = "";
    syncOpenAIUI();
    invalidateOpenAIModels();
    setStatus("openai-status", "OpenAI 키를 현재 브라우저 탭 세션에 저장했습니다.");
  });
  el("forget-openai").addEventListener("click", () => {
    openaiApiKey = "";
    sessionStorage.removeItem("rag-openai-api-key");
    syncOpenAIUI();
    invalidateOpenAIModels();
    setStatus("openai-status", "세션에 저장된 OpenAI 키를 지웠습니다.");
  });

  // Home
  el("home-refresh").addEventListener("click", () => whileLoading(viewEl("home"), refreshHome));

  // Playground
  el("pg-refresh-meta").addEventListener("click", () => whileLoading(viewEl("playground"), () => initPlayground(true)));
  el("pg-index").addEventListener("change", () => { updateIndexNote(); bindPlaygroundConfig(state.pgConfig || state.defaultConfig); });
  el("pg-pipeline-open").addEventListener("click", openPlaygroundPipeline);
  el("pg-pipeline-apply").addEventListener("click", applyPlaygroundPipeline);
  for (const id of PREF_FIELDS) el(id).addEventListener("change", () => savePref(id));
  el("pg-gold-add").addEventListener("click", addGoldPage);
  el("pg-gold-page").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addGoldPage(); } });
  const openBuild = () => {
    setStatus("pg-build-status");
    openModal("pg-build-panel");
    prepareBuildForm().catch((err) => setStatus("pg-build-status", err.message, "error"));
  };
  for (const btn of document.querySelectorAll("[data-open-build]")) btn.addEventListener("click", openBuild);
  el("pg-adv-reset").addEventListener("click", () => {
    state.pgEditor?.set(state.defaultConfig);
    setStatus("pg-pipeline-status", "기본 설정으로 되돌렸습니다. '적용'을 눌러야 반영됩니다.");
  });
  el("toast-close").addEventListener("click", () => { el("toast").hidden = true; });
  el("cache-clear-all").addEventListener("click", () => clearCache(null, "전체", 0));
  el("pg-provider").addEventListener("change", syncPlaygroundModels);
  el("pg-model").addEventListener("focus", () => { if (el("pg-provider").value === "openai") loadOpenAIModels(); });
  for (const btn of document.querySelectorAll("[data-open-access]")) btn.addEventListener("click", () => openModal("access", "openai-key"));
  el("pg-cancel").addEventListener("click", () => state.queryAbort?.abort());
  el("home-exp-dataset").addEventListener("change", renderHomeExperimentChart);
  el("pg-mode").addEventListener("change", () => {
    el("pg-gold-wrap").hidden = el("pg-mode").value !== "gold_context";
  });
  el("pg-form").addEventListener("submit", (e) => whileLoading(document.querySelector(".pg-main"), () => runPlaygroundQuery(e)));
  el("pg-open-build").addEventListener("click", () => {
    setStatus("pg-build-status");
    openModal("pg-build-panel");
    prepareBuildForm().catch((err) => setStatus("pg-build-status", err.message, "error"));
  });
  el("pg-close-build").addEventListener("click", () => closeModal("pg-build-panel"));
  el("pg-build-form").addEventListener("submit", submitIndexBuild);
  el("pg-close-cite").addEventListener("click", () => closeModal("pg-citation-preview"));
  el("pg-open-trace-btn").addEventListener("click", () => {
    if (state.lastQueryResult?.trace_id) navigate("traces", { trace: state.lastQueryResult.trace_id });
  });

  // Lab
  for (const btn of document.querySelectorAll("[data-lab-tab]")) {
    btn.addEventListener("click", () => switchLabTab(btn.dataset.labTab));
  }
  el("pdf-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const doc = el("pdf-doc-select").value;
    const page = Number(el("pdf-page-num").value) || 1;
    if (!doc) return;
    if (doc !== pdfView.doc) whileLoading(el("lab-pdf"), () => openPdfDocument(doc, page));
    else scrollToPdfPage(page, true);
  });
  el("pdf-doc-select").addEventListener("change", () => whileLoading(el("lab-pdf"), () => openPdfDocument(el("pdf-doc-select").value, 1)));
  for (const id of ["pdf-strip-bc", "pdf-extract-tables", "pdf-extract-images", "pdf-parser"]) {
    el(id).addEventListener("change", () => { if (pdfView.doc) whileLoading(el("lab-pdf"), () => openPdfDocument(pdfView.doc, pdfView.current || 1)); });
  }
  el("pdf-show-text").addEventListener("change", () => {
    const keep = pdfView.current || 1;
    el("pdf-result").classList.toggle("no-text", !el("pdf-show-text").checked);
    scrollToPdfPage(keep);
  });
  el("pdf-scroll").addEventListener("scroll", () => {
    if (pdfView.scrollRaf) return;
    pdfView.scrollRaf = requestAnimationFrame(() => {
      pdfView.scrollRaf = 0;
      updateCurrentPdfPage();
    });
  }, { passive: true });
  el("pg-cite-open-pdf").addEventListener("click", () => {
    const btn = el("pg-cite-open-pdf");
    closeModal("pg-citation-preview");
    navigate("lab", { doc: btn.dataset.doc, page: btn.dataset.page });
  });
  el("chunk-form").addEventListener("submit", (e) => whileLoading(el("lab-chunking"), () => runChunkingLab(e)));
  el("embed-form").addEventListener("submit", (e) => whileLoading(el("lab-embedding"), () => runEmbeddingLab(e)));
  el("embed-form").addEventListener("input", clearEmbeddingSearch);
  el("embed-provider").addEventListener("change", () => syncEmbeddingModels());
  el("embed-model").addEventListener("focus", () => { if (el("embed-provider").value === "openai") loadOpenAIModels(); });
  el("embed-model").addEventListener("change", () => {
    embeddingSelections.set(el("embed-provider").value, el("embed-model").value);
    showEmbeddingModelInput();
  });
  el("embed-live-run").addEventListener("click", searchFromEmbedding);
  el("ret-form").addEventListener("submit", (e) => whileLoading(el("lab-retrieval"), () => runRetrievalLab(e)));
  for (const button of document.querySelectorAll("[data-save-stage]")) {
    button.addEventListener("click", () => openStageSetting(button.dataset.saveStage));
  }
  el("stage-save-form").addEventListener("submit", saveStageSetting);

  // Traces & Compare
  el("traces-refresh").addEventListener("click", () => whileLoading(viewEl("traces"), () => refreshTraces()));
  const reloadTraceList = () => whileLoading(el("trace-list").closest(".list-pane"), async () => {
    state.selectedTraceId = null;
    setRouteParams({ trace: null });
    await loadTraceList(false);
  });
  el("trace-filter").addEventListener("submit", (e) => { e.preventDefault(); reloadTraceList(); });
  el("trace-source").addEventListener("change", reloadTraceList);
  el("trace-errors").addEventListener("change", reloadTraceList);
  el("trace-more").addEventListener("click", () => withBusyButton(el("trace-more"), () => loadTraceList(true)));
  setupRunCombobox("a");
  setupRunCombobox("b");
  el("cmp-source").addEventListener("change", () => loadCompareRuns().catch((err) => setStatus("cmp-status", err.message, "error")));
  for (const btn of document.querySelectorAll("[data-trace-tab]")) {
    btn.addEventListener("click", () => switchTraceTab(btn.dataset.traceTab));
  }
  el("cmp-run-btn").addEventListener("click", () => whileLoading(el("trace-tab-compare"), loadRunComparison));
  el("cmp-swap-btn").addEventListener("click", () => {
    swapCompareRuns();
    whileLoading(el("trace-tab-compare"), loadRunComparison);
  });

  // Experiments
  el("exp-refresh").addEventListener("click", () => whileLoading(viewEl("experiments"), refreshExperiments));
  el("exp-toggle-create").addEventListener("click", () => {
    setStatus("exp-comparison-status");
    openModal("exp-comparison-panel", "exp-comparison-name");
    el("exp-comparison-submit").disabled = true;
    prepareComparisonForm().then(() => { el("exp-comparison-submit").disabled = false; })
      .catch((err) => setStatus("exp-comparison-status", err.message, "error"));
  });
  el("exp-comparison-form").addEventListener("submit", submitComparison);
  el("exp-comparison-panel").addEventListener("scroll", positionComparisonSettingOptions);
  (window.visualViewport || window).addEventListener("resize", positionComparisonSettingOptions);
  window.visualViewport?.addEventListener("scroll", positionComparisonSettingOptions);
  let expSearchTimer = 0;
  el("exp-search").addEventListener("input", () => {
    clearTimeout(expSearchTimer);
    expSearchTimer = setTimeout(renderExperimentList, 150);
  });
  el("exp-filter").addEventListener("submit", (e) => { e.preventDefault(); renderExperimentList(); });
  el("exp-sort").addEventListener("change", renderExperimentList);
  el("exp-more").addEventListener("click", () => {
    state.expListLimit += EXP_PAGE_SIZE;
    renderExperimentList({ keepLimit: true });
  });
  el("exp-dataset-filter").addEventListener("change", renderExperimentList);
  el("exp-result-filter").addEventListener("change", () => {
    state.resultLimit = RESULT_PAGE_SIZE;
    renderExpResults(state.selectedExpId);
  });
  el("exp-results-more").addEventListener("click", () => {
    state.resultLimit = (state.resultLimit || RESULT_PAGE_SIZE) + RESULT_PAGE_SIZE;
    renderExpResults(state.selectedExpId);
  });
  for (const btn of document.querySelectorAll(".results-table .sort-btn")) {
    btn.addEventListener("click", () => {
      const prev = state.resultSort || { key: "idx", dir: 1 };
      state.resultSort = { key: btn.dataset.sort, dir: prev.key === btn.dataset.sort ? -prev.dir : 1 };
      renderExpResults(state.selectedExpId);
    });
  }
  el("exp-compare-select").addEventListener("change", () => {
    if (state.selectedExpId) openExperimentDetail(state.selectedExpId);
  });

  // Artifacts
  el("artifact-filter").addEventListener("submit", (e) => {
    e.preventDefault();
    state.artifact.page = 0;
    whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
  });
  el("category").addEventListener("change", () => {
    state.artifact.page = 0;
    whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
  });
  el("previous-page").addEventListener("click", () => {
    if (state.artifact.page > 0) state.artifact.page -= 1;
    whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
  });
  el("next-page").addEventListener("click", () => {
    state.artifact.page += 1;
    whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
  });
  el("artifact-row-form").addEventListener("submit", (e) => {
    e.preventDefault();
    openArtifact(state.artifact.path, Number(el("artifact-row").value));
  });
  el("download-artifact").addEventListener("click", () => downloadArtifact(state.artifact.path, "artifact-detail-status"));
  el("artifact-preview-download").addEventListener("click", () => downloadArtifact(artifactPreview.path, "artifact-preview-status"));
  el("artifact-preview-row-form").addEventListener("submit", (e) => {
    e.preventDefault();
    openArtifactPreview(artifactPreview.path, Number(el("artifact-preview-row").value), artifactPreview.options);
  });
  el("artifact-preview").addEventListener("close", () => {
    if (el("artifact-preview").open) return;
    ++artifactPreview.request;
    el("artifact-preview-content").replaceChildren();
  });
  el("import-artifacts").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    setStatus("artifact-status", "기존 파일을 확인하는 중입니다.", "loading");
    try {
      const { count } = await apiRequest("/artifacts/import", { method: "POST" });
      await whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
      setStatus("artifact-status", count ? `${count}개 파일을 가져왔습니다.` : "새로 가져올 파일이 없습니다.");
    } catch (err) {
      setStatus("artifact-status", err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });
}

syncOpenAIUI();
bindEvents();
bindWorkEvents();

restorePrefs(["pg-b-user"]);
apiRequest("/session").then((sess) => {
  sessionState = sess;
  syncAuthUI();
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
}).catch(() => {}).finally(() => {
  if (sessionState.google_enabled && !sessionState.google_user) return;
  renderRoute();
  pollJobs();
});
