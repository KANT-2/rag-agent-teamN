"use strict";

const workUi = { request: 0, catalog: null, work: null, stage: null, offset: 0, settings: [], submitting: new Set(), poll: 0 };
const WORK_PAGE_SIZE = 8;

function workHref(workId, stage = null) {
  return `#rag-work?${qs({ work: workId, stage })}`;
}

function workPath(workId, stage = null) {
  return `/rag-work/${encodeURIComponent(workId)}${stage ? `/steps/${encodeURIComponent(stage)}` : ""}`;
}

async function renderWorkRoute(params) {
  const request = ++workUi.request;
  clearTimeout(workUi.poll);
  const workId = params.get("work");
  const sameWork = workId && workUi.work?.work_id === workId && !el("work-detail").hidden;
  el("work-start").hidden = Boolean(workId);
  if (!sameWork) el("work-detail").hidden = true;
  el("work-back").hidden = !workId;
  if (!sameWork) el("work-title").textContent = "단계별 RAG 작업";
  el("work-run").disabled = true;
  el("work-save").disabled = true;
  setStatus("work-status", "", "loading");
  try {
    const [catalog, data, saved] = await Promise.all([
      workUi.catalog || apiRequest("/rag-work/catalog"),
      apiRequest(workId ? workPath(workId) : "/rag-work"),
      workId ? apiRequest("/stage-settings") : null,
      workId ? ensureOperators() : null,
    ]);
    if (request !== workUi.request || parseHash().view !== "rag-work") return;
    workUi.catalog = catalog;
    if (!workId) {
      renderWorkList(data);
      if (data.some((work) => workJobActive(work.job))) watchWork();
    } else {
      const stage = catalog.workflow.find((item) => item.key === params.get("stage"))
        ?? catalog.workflow.find((item) => item.key === (data.next_stage || "validation"));
      const detail = await apiRequest(workPath(workId, stage.key));
      if (request !== workUi.request || parseHash().view !== "rag-work") return;
      workUi.work = data;
      workUi.stage = stage;
      workUi.settings = saved.settings;
      workUi.offset = 0;
      setRouteParams({ stage: stage.key });
      renderWorkStage(detail);
      if (workJobActive(data.job)) watchWork();
    }
    setStatus("work-status");
  } catch (err) {
    if (request === workUi.request) setStatus("work-status", err.message, "error");
  }
}

function renderWorkList(works) {
  const documents = workUi.catalog.documents;
  const source = el("work-source");
  const previous = source.value;
  source.replaceChildren(...documents.map((name) => h("option", { value: name, text: name })));
  if (documents.includes(previous)) source.value = previous;
  el("work-create-submit").disabled = !documents.length;
  el("work-list").replaceChildren(...works.map((work) => h("li", {},
    h("a", { href: workHref(work.work_id), class: "work-list-link" },
      h("strong", { text: work.name }),
      h("span", { class: "small faint", text: `${work.source_file} · ${work.completed.length}/${workUi.catalog.workflow.length} 단계` }),
      work.job ? h("span", { class: "small", text: workJobText(work.job) }) : null,
      work.comparison ? h("span", { class: "small faint", text: `A 기준 · ${work.comparison.name}` }) : null))));
  if (!works.length) el("work-list").append(h("li", { class: "faint", text: "아직 시작한 작업이 없습니다." }));
}

function workJobActive(job) {
  return job?.status === "queued" || job?.status === "running";
}

function workJobText(job) {
  const stage = STAGE_SETTING_LABELS[job.stage];
  if (job.status === "failed") return `${stage} 실행 실패 · ${job.error}`;
  if (job.status === "done") return `${stage} 실행 완료`;
  const { completed, total, message } = job.progress;
  return `${stage} · ${message}${total ? ` (${Math.round(completed * 100 / total)}%)` : ""}`;
}

function syncWorkJob() {
  const { work, stage } = workUi;
  const { job } = work;
  const active = workJobActive(job);
  const blocked = active || workUi.submitting.has(work.work_id);
  el("work-job").hidden = !job;
  if (job) {
    const invalidated = job.invalidated?.length
      ? ` · 다시 실행할 단계 ${job.invalidated.map((key) => STAGE_SETTING_LABELS[key]).join(", ")}` : "";
    setStatus("work-job-status", workJobText(job) + invalidated, job.status === "failed" ? "error" : "");
    const bar = el("work-job-progress");
    bar.hidden = !active;
    if (job.progress.total) {
      bar.max = job.progress.total;
      bar.value = job.progress.completed;
    } else bar.removeAttribute("value");
  }
  el("work-run").disabled = blocked || !work.ready.includes(stage.key);
  el("work-save").disabled = blocked;
  el("work-compare").disabled = blocked;
}

function watchWork() {
  clearTimeout(workUi.poll);
  const request = workUi.request;
  workUi.poll = setTimeout(async () => {
    const route = parseHash();
    if (route.view !== "rag-work" || request !== workUi.request) return;
    const workId = route.params.get("work");
    try {
      if (!workId) {
        const items = await apiRequest("/rag-work");
        if (request !== workUi.request || parseHash().view !== "rag-work") return;
        renderWorkList(items);
        if (items.some((work) => workJobActive(work.job))) watchWork();
      } else {
        const current = await apiRequest(workPath(workId));
        if (request !== workUi.request || parseHash().view !== "rag-work") return;
        const finished = workJobActive(workUi.work.job) && current.job?.status === "done";
        if (!workJobActive(current.job) && (finished || current.revision !== workUi.revision)) {
          await renderWorkRoute(route.params);
        } else {
          workUi.work = current;
          syncWorkJob();
          if (workJobActive(current.job)) watchWork();
        }
      }
    } catch {
      if (request === workUi.request) watchWork();
    }
  }, 1200);
}

async function createWork(event) {
  event.preventDefault();
  const button = el("work-create-submit");
  await withBusyButton(button, async () => {
    const work = await apiRequest("/rag-work", { method: "POST", body: {
      source_file: el("work-source").value, question: el("work-question").value, name: el("work-name").value,
    } });
    el("work-create").reset();
    navigate("rag-work", { work: work.work_id, stage: "parse" });
  }, "work-status");
}

function renderWorkStage(detail) {
  const { work, stage, catalog } = workUi;
  el("work-title").textContent = work.name;
  el("work-document").replaceChildren(pdfLink(work.source_file, 1, work.source_file));
  if (work.comparison) el("work-document").append(h("span", { text: ` · A 기준: ${work.comparison.name}` }),
    h("span", { text: " · 비교할 단계를 골라 설정을 바꾸고 실행하세요." }));
  el("work-current-question").textContent = work.question;
  el("work-steps").replaceChildren(...catalog.workflow.map((item) => {
    const done = work.completed.includes(item.key);
    return h("li", {}, h("a", { href: workHref(work.work_id, item.key), "aria-current": item.key === stage.key ? "step" : null },
      h("span", { text: item.label }), h("small", { text: done ? "완료" : work.ready.includes(item.key) ? "실행 가능" : "대기" })));
  }));
  el("work-stage-title").textContent = stage.label;
  el("work-stage-note").textContent = stage.help;
  const missing = detail.inputs.filter((input) => input.summary === null).map((input) => STAGE_SETTING_LABELS[input.stage]);
  el("work-inputs").replaceChildren(...[
    ...(detail.inputs.length ? [h("div", { class: "actions work-input-links" }, h("span", { class: "small", text: "받는 결과" }),
      ...detail.inputs.map((input) => h("a", { href: workHref(work.work_id, input.stage), class: "small",
        text: STAGE_SETTING_LABELS[input.stage] })))] : []),
    missing.length ? h("p", { class: "note", text: `${missing.join(", ")} 단계부터 실행하세요.` }) : null,
  ].filter(Boolean));
  workUi.revision = detail.revision;
  el("work-run").textContent = detail.result && !detail.matches_baseline ? "이 단계 다시 실행" : "이 단계 실행";
  setStatus("work-stage-status");
  renderWorkEditor(detail.config);
  renderWorkPresets();
  renderWorkResults(detail);
  syncWorkJob();
  el("work-detail").hidden = false;
}

function renderWorkEditor(value) {
  const target = el("work-editor");
  const stage = workUi.stage;
  const config = structuredClone(value);
  const changed = () => {};
  const custom = (schema, values, modelKind) => paramForm(schema, values, {}, changed, modelKind);
  const render = () => {
    if (stage.kind === "chunking" || stage.kind === "list") {
      const input = structuredClone(workUi.catalog.config);
      input[stage.key] = stage.kind === "list" ? config.steps : config;
      const editor = buildPipelineEditor(target, { parts: [stage.key], open: [stage.key], validateOnChange: false });
      editor.set(input, { resolve: false });
      workUi.read = () => {
        const selected = editor.get()[stage.key];
        return stage.kind === "list" ? { steps: selected } : selected;
      };
      return;
    }
    workUi.read = () => structuredClone(config);
    if (stage.kind === "fields") {
      target.replaceChildren(custom(stage.schema, config));
      return;
    }

    const wrapped = stage.kind === "optional" || stage.kind === "fusion";
    const step = wrapped ? config.step : config;
    const choices = opsFor(stage.slot).filter((op) => !stage.choices.length || stage.choices.includes(op.name));
    const select = h("select", {},
      stage.kind === "optional" ? h("option", { value: "", text: "사용 안 함" }) : null,
      ...choices.map((op) => h("option", { value: op.name, text: op.label })));
    select.value = step?.op || "";
    select.addEventListener("change", () => {
      const info = opInfo(stage.slot, select.value);
      const selected = info ? { op: info.name, params: schemaDefaults(info.schema) } : null;
      if (stage.key === "generation" && selected?.op === "mock") selected.params.model = "mock";
      if (wrapped) config.step = selected;
      else Object.assign(config, selected);
      render();
      target.querySelector("select").focus();
    });
    const info = step && opInfo(stage.slot, step.op);
    const schema = info ? structuredClone(info.schema) : null;
    if (stage.slot === "retrieve" && schema?.properties) delete schema.properties.index;
    if (stage.key === "prompt" && step.op === "manual_qa") {
      const editableSchema = opInfo("prompt", "custom").schema;
      const initial = schemaDefaults(editableSchema);
      const version = schema.properties.version;
      initial.system = version["x-prompt-text"][step.params?.version || version.default];
      const draft = { ...initial };
      workUi.read = () => draft.system === initial.system && draft.user_template === initial.user_template
        ? structuredClone(config) : { op: "custom", params: { ...draft } };
      target.replaceChildren(h("label", { class: "field" }, "기법", select),
        paramForm(schema, step.params ||= {}, {}, render), custom(editableSchema, draft));
      return;
    }
    target.replaceChildren(h("label", { class: "field" }, "기법", select),
      ...(info?.description ? [h("p", { class: "field-note", text: info.description })] : []),
      ...(schema ? [custom(schema, step.params ||= {}, openaiModelKind(stage.slot, step.op))].filter(Boolean) : []),
      ...(stage.kind === "fusion" ? [custom(stage.schema, config)] : []));
  };
  render();
}

function renderWorkPresets(preferred = "") {
  const { stage, settings } = workUi;
  const options = settings.filter((item) => item.stage === stage.key);
  const target = el("work-presets");
  target.replaceChildren();
  if (!options.length) return;
  target.append(comparisonSettingPicker("work-preset", "", "저장한 설정", [
    { value: "", name: "설정 선택" },
    ...options.map((item) => ({ value: item.setting_id, name: item.name, summary: stageSettingSummary(stage.key, item.config) })),
  ], preferred, (id) => {
    const item = options.find((setting) => setting.setting_id === id);
    if (item) renderWorkEditor(item.config);
  }));
}

function readWorkConfig() {
  document.activeElement?.blur();
  const invalid = el("work-editor").querySelector('[aria-invalid="true"]');
  if (invalid) {
    setStatus("work-stage-status", "입력한 설정 값을 확인하세요.", "error");
    invalid.focus();
    return null;
  }
  return el("work-stage-form").reportValidity() ? workUi.read() : null;
}

async function runWorkStage(event) {
  event.preventDefault();
  const config = readWorkConfig();
  if (!config) return;
  const { work, stage, revision } = workUi;
  const button = el("work-run");
  workUi.submitting.add(work.work_id);
  button.setAttribute("aria-busy", "true");
  syncWorkJob();
  setStatus("work-stage-status", "실행을 요청하는 중입니다.");
  try {
    const job = await apiRequest(`${workPath(work.work_id, stage.key)}/start`, {
      method: "POST", body: { config, revision }, keepalive: true,
      sendOpenAI: ["embed", "query_embedding", "generation"].includes(stage.key),
    });
    const route = parseHash();
    if (route.view !== "rag-work") return;
    if (route.params.get("work") === work.work_id) {
      workUi.work.job = job;
      setStatus("work-stage-status");
      syncWorkJob();
      watchWork();
      if (compactLayout.matches) el("work-job").scrollIntoView({ block: "center" });
    } else if (!route.params.has("work")) {
      await renderWorkRoute(route.params);
    }
  } catch (err) {
    if (parseHash().params.get("work") === work.work_id) setStatus("work-stage-status", err.message, "error");
  } finally {
    workUi.submitting.delete(work.work_id);
    button.removeAttribute("aria-busy");
    if (parseHash().params.get("work") === work.work_id) syncWorkJob();
  }
}

function workResultRow(row, offset) {
  if (typeof row === "number") return h("li", { class: "mono", text: `${offset + 1}번째 값 · ${row.toFixed(6)}` });
  if (row.role) return h("li", {},
    h("strong", { text: { system: "시스템 지시문", user: "사용자 메시지", assistant: "어시스턴트 메시지" }[row.role] || row.role }),
    h("pre", { class: "code-box", text: row.content }));
  const pages = row.pdf_pages ?? (row.pdf_page ? [row.pdf_page] : []);
  const title = [row.rank ? `${row.rank}위` : null, row.level, row.section_title || row.source_file || row.chunk_id,
    row.score == null ? null : `점수 ${row.score.toFixed(4)}`].filter(Boolean).join(" · ");
  return h("li", { class: "work-row" }, h("strong", { text: title }),
    pages.length && row.source_file ? pdfLink(row.source_file, pages[0], `PDF ${pages.join(", ")}쪽`) : null,
    row.text ? h("pre", { class: "code-box", text: row.text }) : null,
    row.notes?.length ? h("p", { class: "note", text: row.notes.join(" · ") }) : null);
}

function workResultPanel(result, label, offset) {
  const summary = result?.summary;
  const stage = workUi.stage.key;
  return h("article", { class: label ? "work-arm" : "" },
    label ? h("h3", { text: label }) : null,
    summary ? h("div", { class: "form-stack" },
      h("p", { class: "small faint", text: stageSettingSummary(stage, result.config) }),
      summary.answer ? h("p", { class: "comparison-answer", text: summary.answer }) : null,
      summary.normalized ? h("p", { class: "comparison-answer", text: summary.normalized }) : null,
      h("p", { class: "small faint", text: [
        summary.pages != null ? `PDF ${summary.pages}쪽` : null,
        summary.chunks != null ? `${summary.chunks}개 청크` : null,
        (summary.dimension ?? summary.vector_dimension) != null ? `${summary.dimension ?? summary.vector_dimension}차원` : null,
        summary.hits != null ? `검색 결과 ${summary.hits}개` : null,
        summary.included != null ? `근거 ${summary.included}개 · 제외 ${summary.excluded}개 · ${summary.tokens} 토큰` : null,
        summary.messages != null ? `메시지 ${summary.messages}개 · 인용 라벨 ${summary.citations}개` : null,
        summary.detected_models?.length ? `대상 모델 ${summary.detected_models.join(", ")}` : null,
        summary.status ? statusLabel(summary.status) : null,
        summary.validation_enabled === false || summary.skipped ? "사용 안 함" : null,
      ].filter(Boolean).join(" · ") }),
      summary.notes?.length ? h("p", { class: "note", text: summary.notes.join(" · ") }) : null,
      h("div", { class: "actions" },
        summary.artifact ? artifactLink(summary.artifact, summary.pages ? "PDF 추출물 보기" : "벡터 행 보기") : null,
        result.trace_id ? h("a", { class: "btn btn-sm", href: `#traces?${qs({ trace: result.trace_id })}`, text: "Trace 보기" }) : null),
      result.rows.length ? h("ol", { class: "rows work-result-rows" },
        ...result.rows.map((row, index) => workResultRow(row, offset + index))) : null)
      : h("p", { class: "empty", text: "이 단계를 실행하면 결과가 여기에 표시됩니다." }));
}

function renderWorkResults(detail) {
  const { stage, work, offset, catalog } = workUi;
  const { baseline, result, matches_baseline: matches } = detail;
  const container = el("work-result");
  container.classList.toggle("work-results-pair", Boolean(baseline));
  container.replaceChildren();
  if (baseline) container.append(workResultPanel(baseline, "A 기준", offset));
  container.append(workResultPanel(result, baseline ? "B 비교" : matches ? "A에서 가져온 결과" : "", offset));
  const next = catalog.workflow[catalog.workflow.findIndex((item) => item.key === stage.key) + 1];
  el("work-next").hidden = !result || !next;
  if (next) el("work-next").href = workHref(work.work_id, next.key);
  el("work-compare").hidden = !(result && stage.key === "validation" && !work.comparison);
  const total = Math.max(result?.total || 0, baseline?.total || 0);
  el("work-pagination").hidden = total <= WORK_PAGE_SIZE;
  el("work-prev-page").disabled = offset === 0;
  el("work-next-page").disabled = offset + WORK_PAGE_SIZE >= total;
  el("work-page-note").textContent = `${offset + 1}–${Math.min(offset + WORK_PAGE_SIZE, total)} / ${total}`;
}

async function moveWorkPage(direction) {
  const { work, stage } = workUi;
  const request = workUi.request;
  const offset = workUi.offset + direction * WORK_PAGE_SIZE;
  try {
    const detail = await apiRequest(`${workPath(work.work_id, stage.key)}?${qs({ offset, limit: WORK_PAGE_SIZE })}`);
    if (request !== workUi.request) return;
    workUi.offset = offset;
    renderWorkResults(detail);
  } catch (err) {
    setStatus("work-stage-status", err.message, "error");
  }
}

async function createWorkComparison() {
  await withBusyButton(el("work-compare"), async () => {
    const work = await apiRequest(`${workPath(workUi.work.work_id)}/comparison`, {
      method: "POST", body: { revision: workUi.revision },
    });
    navigate("rag-work", { work: work.work_id, stage: "parse" });
  }, "work-stage-status");
}

function bindWorkEvents() {
  el("work-create").addEventListener("submit", createWork);
  el("work-stage-form").addEventListener("submit", runWorkStage);
  el("work-save").addEventListener("click", () => {
    const config = readWorkConfig();
    if (config) openNamedStageSetting(workUi.stage.key, config);
  });
  el("work-prev-page").addEventListener("click", () => moveWorkPage(-1));
  el("work-next-page").addEventListener("click", () => moveWorkPage(1));
  el("work-compare").addEventListener("click", createWorkComparison);
  document.addEventListener("stage-setting-saved", ({ detail }) => {
    if (parseHash().view !== "rag-work" || workUi.stage?.key !== detail.stage) return;
    workUi.settings.unshift(detail);
    renderWorkPresets(detail.setting_id);
  });
}
