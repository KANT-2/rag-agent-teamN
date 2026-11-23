import { apiRequest, closeModal, el, fmtMs, h, hitRow, makeKvRow, makeRow, methodLabel, mixedMethods, navigate, openModal, qs, setImage, setStatus, state, whileLoading, withBusyButton } from "./browser.js";
import { buildPipelineEditor, ensureOperators, loadPresets, opInfo, opLabel, opsFor, paramForm, partSummary, presetSelect, schemaDefaults, stepShort } from "./pipeline.js";
import { loadOpenAIModels, modelCatalog, playgroundAnswerSetting, populateIndexSelect, updateOpenAINotes } from "./playground.js";
import { openArtifactPreview } from "./artifacts.js";
import { showToast, watchJob } from "./overview.js";

/* ============================================================================
 * 3. DOCUMENT & ANALYSIS LAB (PDF, Chunking, Embedding, Retrieval)
 * ========================================================================== */
async function initLab(view, params) {
  const statusId = { pdf: "pdf-status", chunking: "chunk-status", embedding: "embed-status", retrieval: "ret-status" }[view];
  try {
    if (view === "embedding" || view === "retrieval") {
      state.indexes = await apiRequest("/indexes");
      if (view === "embedding") {
        await ensureOperators();
        syncEmbeddingModels();
      } else {
        const ready = state.indexes.filter((index) => index.status === "ready");
        populateIndexSelect("ret-index", ready);
        el("ret-run").disabled = !ready.length;
        el("ret-index-empty").hidden = Boolean(ready.length);
      }
      return;
    }
    const docs = await apiRequest("/documents");
    state.documents = docs;
    if (view === "chunking") {
      populateDocSelect("chunk-doc-select", docs);
      await prepareChunkEditor();
      return;
    }
    populateDocSelect("pdf-doc-select", docs);
    await ensureOperators();
    if (!pdfParse) preparePdfParser();
    if (!docs.length) {
      setStatus("pdf-status", "등록된 PDF가 없습니다.");
      return;
    }
    const wantDoc = params.get("doc");
    const wantPage = Number(params.get("page")) || 1;
    if (wantDoc && docs.includes(wantDoc)) {
      el("pdf-doc-select").value = wantDoc;
      if (pdfView.doc === wantDoc && pdfView.pageCount) scrollToPdfPage(wantPage);
      else await openPdfDocument(wantDoc, wantPage);
    } else if (!pdfView.doc) {
      await openPdfDocument(el("pdf-doc-select").value, 1);
    }
  } catch (err) {
    setStatus(statusId, err.message, "error");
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

// PDF는 모든 쪽의 자리를 먼저 만들고 화면 근처에 온 쪽만 불러온다.
const PDF_CACHE_SIZE = 40;
const PDF_CONCURRENCY = 3;
const pdfView = {
  gen: 0, doc: null, pageCount: 0, ratio: 0.707,
  toc: [], tocBase: 2, tocItems: [], activeToc: -1, pinnedToc: -1,
  cache: new Map(), queue: [], inflight: new Set(), observer: null,
  current: 0, scrollRaf: 0,
};

let pdfParse = null;

export function currentPdfParse() {
  return structuredClone(pdfParse);
}

function preparePdfParser() {
  const select = el("pdf-parser");
  const choices = opsFor("parse");
  select.replaceChildren(...choices.map((op) => h("option", { value: op.name, text: op.label })));
  if (choices.some((op) => op.name === "pymupdf")) select.value = "pymupdf";
  renderPdfParser();
}

function renderPdfParser() {
  const op = opInfo("parse", el("pdf-parser").value);
  const params = schemaDefaults(op.schema);
  if ("extract_images" in (op.schema.properties || {})) params.extract_images = false;
  pdfParse = { op: op.name, params };
  el("pdf-parse-params").replaceChildren(paramForm(op.schema, params, {}, reloadPdfPreview));
}

export function changePdfParser() {
  renderPdfParser();
  return reloadPdfPreview();
}

function previewPdfPage(page) {
  return apiRequest("/labs/pdf", { method: "POST", body: {
    filename: pdfView.doc, page, parse: currentPdfParse(), save: false,
  } });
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
      first = await previewPdfPage(Math.max(1, startPage));
    } catch (err) {
      if (err.status !== 404 || startPage === 1) throw err;
      startPage = 1;
      first = await previewPdfPage(1);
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
  const req = previewPdfPage(page)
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
function chunkLanes(res, selectChunk = (level, index) => document.getElementById(`chunk-row-${level}-${index}`)?.scrollIntoView({ block: "nearest" })) {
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
        onclick: () => selectChunk(lv, i, c) });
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
  setStatus("chunk-status", "나누는 중…", "loading");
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
const embeddingParameters = new Map();
const embeddingChunks = new Map();
let renderedEmbeddingModel;

function indexedEmbeddingModels() {
  return state.indexes.flatMap((index) => index.pipeline?.indexes?.map((item) => item.embedder).filter(Boolean) ||
    (index.embed_config?.provider ? [{ op: index.embed_config.provider, params: index.embed_config }] : []));
}

function showEmbeddingModelInput() {
  const custom = el("embed-model").value === "custom";
  el("embed-custom-label").hidden = !custom;
  el("embed-custom-model").required = custom;
  renderEmbeddingParameters();
}

function selectedEmbeddingModel() {
  const value = el("embed-model").value;
  return value === "custom" ? el("embed-custom-model").value.trim() : value;
}

function renderEmbeddingParameters() {
  const provider = el("embed-provider").value;
  const model = selectedEmbeddingModel();
  const key = JSON.stringify([provider, model]);
  const schema = opInfo("embed", provider)?.schema;
  if (!schema || key === renderedEmbeddingModel) return;
  renderedEmbeddingModel = key;
  const properties = Object.fromEntries(Object.entries(schema.properties).filter(([name]) => ["dim", "batch_size"].includes(name)));
  const indexed = indexedEmbeddingModels().find((item) => item.op === provider && item.params?.model === model);
  const values = embeddingParameters.get(key) || Object.fromEntries(Object.keys(properties)
    .filter((name) => indexed?.params?.[name] != null).map((name) => [name, indexed.params[name]]));
  embeddingParameters.set(key, values);
  el("embed-parameters").replaceChildren(paramForm({ ...schema, properties }, values, {}, clearEmbeddingSearch, null, model));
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
    setStatus("chunk-status", "청크는 32개까지 비교할 수 있습니다.", "error");
    return;
  }
  embeddingChunks.delete(chunk.chunk_id);
  embeddingChunks.set(chunk.chunk_id, { label, text: chunk.text, chunk, pipeline,
    setup: JSON.stringify({ ...pipeline, level: chunk.level }) });
  renderEmbeddingChunks();
  el("embed-result").hidden = true;
  clearEmbeddingSearch();
  navigate("embedding");
}

function currentEmbedding() {
  const provider = el("embed-provider").value;
  const model = selectedEmbeddingModel();
  if (!model) throw new Error("임베딩 모델을 선택하거나 이름을 입력하세요.");
  const configured = indexedEmbeddingModels().find((item) => item.op === provider && item.params?.model === model);
  const embed = { ...configured?.params, ...embeddingParameters.get(JSON.stringify([provider, model])), provider, model };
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
    setStatus("embed-status", "텍스트는 1~32개, 각 4,000자 이하입니다.", "error");
    return;
  }
  const query = el("embed-query").value.trim();
  el("embed-result").hidden = true;
  setStatus("embed-status", "계산하는 중…", "loading");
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
  el("embed-live-scope").textContent = provider === "openai" ? "인덱스를 새로 빌드하면 서버의 OpenAI 키를 씁니다." : "";
  el("embed-live-scope").hidden = !el("embed-live-scope").textContent;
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
    setStatus("embed-live-status", "검색하는 중…");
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
      if (index?.status !== "building") throw new Error("인덱스 빌드가 중단되었습니다.");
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
  setStatus("ret-status", "검색하는 중…", "loading");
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
const STAGE_SETTING_ROUTES = { parse: "#pdf", chunking: "#chunking", embed: "#embedding",
  retrieval: "#retrieval", answer: "#playground" };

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
      config = currentPdfParse();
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

export { STAGE_SETTING_LABELS, STAGE_SETTING_ROUTES, chunkLanes, clearEmbeddingSearch, embeddingSelections, figureThumbnails, initLab, openExtractedFigure, openNamedStageSetting, openPdfDocument, openStageSetting, pdfView, populateDocSelect, renderEmbeddingParameters, runChunkingLab, runEmbeddingLab, runRetrievalLab, saveStageSetting, scrollToPdfPage, searchFromEmbedding, setActivePdfToc, showEmbeddingModelInput, stageSettingSummary, syncEmbeddingModels, updateCurrentPdfPage };

export function handlePdfTocPanelToggle(event) {
  if (event.currentTarget.open && pdfView.activeToc >= 0) setActivePdfToc(pdfView.activeToc, true);
}

export function handlePdfFormSubmit(e) {
  e.preventDefault();
  const doc = el("pdf-doc-select").value;
  const page = Number(el("pdf-page-num").value) || 1;
  if (!doc) return;
  if (doc !== pdfView.doc) whileLoading(el("lab-pdf"), () => openPdfDocument(doc, page));
  else scrollToPdfPage(page, true);
}

export function handlePdfDocSelectChange() {
  return whileLoading(el("lab-pdf"), () => openPdfDocument(el("pdf-doc-select").value, 1));
}

export function handlePdfShowTextChange() {
  const keep = pdfView.current || 1;
  el("pdf-result").classList.toggle("no-text", !el("pdf-show-text").checked);
  scrollToPdfPage(keep);
}

export function handlePdfScrollScroll() {
  if (pdfView.scrollRaf) return;
  pdfView.scrollRaf = requestAnimationFrame(() => {
    pdfView.scrollRaf = 0;
    updateCurrentPdfPage();
  });
}

export function handleChunkFormSubmit(e) {
  return whileLoading(el("lab-chunking"), () => runChunkingLab(e));
}

export function handleEmbedFormSubmit(e) {
  return whileLoading(el("lab-embedding"), () => runEmbeddingLab(e));
}

export function handleEmbedProviderChange() {
  return syncEmbeddingModels();
}

export function handleEmbedModelFocus() { if (el("embed-provider").value === "openai") loadOpenAIModels(); }

export function handleEmbedModelChange() {
  embeddingSelections.set(el("embed-provider").value, el("embed-model").value);
  showEmbeddingModelInput();
}

export function handleRetFormSubmit(e) {
  return whileLoading(el("lab-retrieval"), () => runRetrievalLab(e));
}

export function reloadPdfPreview() {
  if (pdfView.doc) whileLoading(el("lab-pdf"), () => openPdfDocument(pdfView.doc, pdfView.current || 1));
}
