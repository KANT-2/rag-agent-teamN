import { BASIS_LABELS, artifactLink, pdfLink, vectorLink } from "./overview.js";
import { PAGE_SIZE, apiRequest, closeModal, el, h, hitRow, makeTag, markListSelected, mixedMethods, openModal, qs, renderSelectableList, revealCompactDetail, setRouteParams, setStatus, sizeLabel, state, whileLoading } from "./browser.js";
import { figureThumbnails } from "./data.js";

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
      ["벡터 행", `${prov.vector_row} (0부터) · ${prov.dim}차원 · 벡터 크기 ${prov.norm}`],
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

export { artifactPreview, downloadArtifact, openArtifact, openArtifactPreview, refreshArtifacts, vectorSourceFacts };

export function handleArtifactFilterSubmit(e) {
  e.preventDefault();
  state.artifact.page = 0;
  whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
}

export function handleCategoryChange() {
  state.artifact.page = 0;
  whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
}

export function handlePreviousPageClick() {
  if (state.artifact.page > 0) state.artifact.page -= 1;
  whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
}

export function handleNextPageClick() {
  state.artifact.page += 1;
  whileLoading(el("artifact-list").closest(".list-pane"), () => refreshArtifacts());
}

export function handleArtifactRowFormSubmit(e) {
  e.preventDefault();
  openArtifact(state.artifact.path, Number(el("artifact-row").value));
}

export function handleDownloadArtifactClick() {
  return downloadArtifact(state.artifact.path, "artifact-detail-status");
}

export function handleArtifactPreviewDownloadClick() {
  return downloadArtifact(artifactPreview.path, "artifact-preview-status");
}

export function handleArtifactPreviewRowFormSubmit(e) {
  e.preventDefault();
  openArtifactPreview(artifactPreview.path, Number(el("artifact-preview-row").value), artifactPreview.options);
}

export function handleArtifactPreviewClose() {
  if (el("artifact-preview").open) return;
  ++artifactPreview.request;
  el("artifact-preview-content").replaceChildren();
}

export async function handleImportArtifactsClick(e) {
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
}
