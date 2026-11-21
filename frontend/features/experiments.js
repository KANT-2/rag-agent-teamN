import { JOB_KIND_LABELS, apiRequest, changedFieldLines, closeModal, el, ensureIndexes, fmtMs, fmtRatio, fmtShort, fmtTime, h, hbar, indexLabel, makeRow, makeTag, manyIndexes, markListSelected, navigate, openModal, pairBar, parseHash, rankStrip, renderSelectableList, revealCompactDetail, setRouteParams, setStatus, stageLabel, state, statusLabel, viewEl, whileLoading, withBusyButton } from "./browser.js";
import { STAGE_SETTING_LABELS, STAGE_SETTING_ROUTES, stageSettingSummary } from "./data.js";
import { artifactLink, pdfLink, watchJob } from "./overview.js";
import { ensureOperators, opLabel } from "./pipeline.js";
import { quickMethod } from "./playground.js";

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
    el("exp-clone-btn").hidden = false;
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
  const btn = h("button", { type: "button", class: `judge-btn ${active ? activeCls : ""}`.trim(), "aria-pressed": String(active), text: label, "data-val": String(correct) });
  btn.addEventListener("click", async () => {
    const group = btn.parentElement;
    const buttons = [...group.querySelectorAll(".judge-btn")];
    for (const b of buttons) b.disabled = true;
    try {
      await apiRequest(`/experiments/${encodeURIComponent(expId)}/judgements`, {
        method: "POST",
        body: { run_id: result.run_id, correct },
      });
      result.answer_correct = correct;
      const clsMap = { true: "active-ok", false: "active-bad", null: "active-none" };
      for (const b of buttons) {
        const isNow = b.dataset.val === String(correct);
        b.setAttribute("aria-pressed", String(isNow));
        b.classList.remove("active-ok", "active-bad", "active-none");
        if (isNow) b.classList.add(clsMap[b.dataset.val]);
      }
      // 표를 다시 그리지 않고 요약 지표만 조용히 갱신해 스크롤·포커스를 유지한다
      const cmpId = el("exp-compare-select").value;
      const [fresh, cmpFresh] = await Promise.all([
        apiRequest(`/experiments/${encodeURIComponent(expId)}`),
        cmpId && cmpId !== expId ? apiRequest(`/experiments/${encodeURIComponent(cmpId)}`) : Promise.resolve(null),
      ]);
      if (expId === state.selectedExpId) renderExperimentSummary(fresh.experiment, cmpFresh?.experiment);
    } catch (err) {
      setStatus("exp-detail-status", err.message, "error");
    } finally {
      for (const b of buttons) b.disabled = false;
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

let datasetConfig = null;
let datasetConfigRequest = 0;

function datasetQuickSettings() {
  return {
    method: el("exp-ds-method").value,
    top_k: el("exp-ds-topk").valueAsNumber,
    rerank: el("exp-ds-rerank").checked,
    model_filter: el("exp-ds-model-filter").checked,
  };
}

export async function loadDatasetExperimentConfig() {
  const parentId = el("exp-ds-parent").value || null;
  const request = ++datasetConfigRequest;
  datasetConfig = null;
  el("exp-ds-submit").disabled = true;
  setStatus("exp-dataset-status", "실험 설정을 불러오는 중입니다.");
  try {
    const config = await apiRequest(parentId ? `/experiments/${encodeURIComponent(parentId)}/config` : "/config/default");
    if (request !== datasetConfigRequest || !el("exp-dataset-panel").open) return;
    const stage = config.retrieval.at(-1);
    const rerank = config.post.find((step) => step.op === "rerank");
    el("exp-ds-method").value = quickMethod(config);
    el("exp-ds-topk").value = rerank?.params?.top_k ?? stage.top_k;
    el("exp-ds-rerank").checked = Boolean(rerank);
    el("exp-ds-model-filter").checked = stage.use_model_filter !== false;
    datasetConfig = { parentId, config, initial: datasetQuickSettings() };
    el("exp-ds-submit").disabled = !el("exp-ds-dataset").value;
    setStatus("exp-dataset-status");
  } catch (err) {
    if (request === datasetConfigRequest) setStatus("exp-dataset-status", err.message, "error");
  }
}

async function openDatasetExperimentDialog(cloneExpId = null) {
  ++datasetConfigRequest;
  datasetConfig = null;
  setStatus("exp-dataset-status");
  openModal("exp-dataset-panel", "exp-ds-name");
  el("exp-ds-submit").disabled = true;
  try {
    const datasets = await apiRequest("/datasets");
    const dsSel = el("exp-ds-dataset");
    dsSel.replaceChildren(...(datasets.length
      ? datasets.map((d) => h("option", { value: d, text: d }))
      : [h("option", { value: "", text: "데이터셋 없음" })]));
    const parentSel = el("exp-ds-parent");
    parentSel.replaceChildren(
      h("option", { value: "", text: "기본 설정 (baseline)" }),
      ...(state.experiments || []).map((e) => h("option", { value: e.experiment_id, text: `${e.name} (${e.dataset_name} · ${fmtTime(e.created_at)})` })),
    );
    const base = cloneExpId ? state.experiments.find((e) => e.experiment_id === cloneExpId) : null;
    el("exp-dataset-title").textContent = base ? `실험 복제 · ${base.name}` : "새 데이터셋 실험";
    el("exp-ds-name").value = base ? `${base.name}-copy` : "";
    if (base && datasets.includes(base.dataset_name)) dsSel.value = base.dataset_name;
    parentSel.value = base ? base.experiment_id : "";
    el("exp-ds-owner").value = base?.owner || el("pg-user")?.value?.trim() || "web";
    el("exp-ds-purpose").value = base?.purpose || "";
    el("exp-ds-hypothesis").value = base?.hypothesis || "";
    el("exp-ds-repeats").value = base?.notes?.repeats ?? 1;
    el("exp-ds-generate").checked = Boolean(base?.notes?.generate);
    await loadDatasetExperimentConfig();
  } catch (err) {
    setStatus("exp-dataset-status", err.message, "error");
  }
}

async function submitDatasetExperiment(event) {
  event.preventDefault();
  const name = el("exp-ds-name").value.trim();
  const dataset = el("exp-ds-dataset").value;
  const owner = el("exp-ds-owner").value.trim() || "web";
  if (!name || !dataset) {
    setStatus("exp-dataset-status", "실험 이름과 데이터셋을 입력하세요.", "error");
    return;
  }
  const parentId = el("exp-ds-parent").value || null;
  if (!datasetConfig || datasetConfig.parentId !== parentId) return;
  const { config, initial } = datasetConfig;
  const quick = Object.fromEntries(Object.entries(datasetQuickSettings())
    .filter(([key, value]) => value !== initial[key] && !(key === "method" && value === "custom")));
  await withBusyButton(el("exp-ds-submit"), async () => {
    const res = await apiRequest("/experiments", {
      method: "POST",
      body: {
        name, owner, dataset, config, quick,
        purpose: el("exp-ds-purpose").value.trim(),
        hypothesis: el("exp-ds-hypothesis").value.trim(),
        parent_experiment_id: parentId,
        repeats: Number(el("exp-ds-repeats").value) || 1,
        generate: el("exp-ds-generate").checked,
        enqueue: true,
      },
    });
    if (res.job_id) watchJob(res.job_id);
    closeModal("exp-dataset-panel");
    navigate("experiments", { exp: res.experiment_id });
    await refreshExperiments();
  }, "exp-dataset-status");
}

export { EXP_PAGE_SIZE, RESULT_PAGE_SIZE, comparisonSettingPicker, jobProgress, jobRow, openExperimentDetail, positionComparisonSettingOptions, prepareComparisonForm, refreshExperiments, renderExpResults, renderExperimentList, submitComparison, submitDatasetExperiment };

export function handleExpToggleDatasetClick() {
  return openDatasetExperimentDialog(null);
}

export function handleExpCloneClick() {
  return openDatasetExperimentDialog(state.selectedExpId);
}

export function handleExpRefreshClick() {
  return whileLoading(viewEl("experiments"), refreshExperiments);
}

export function handleExpToggleCreateClick() {
  setStatus("exp-comparison-status");
  openModal("exp-comparison-panel", "exp-comparison-name");
  el("exp-comparison-submit").disabled = true;
  prepareComparisonForm().then(() => { el("exp-comparison-submit").disabled = false; })
    .catch((err) => setStatus("exp-comparison-status", err.message, "error"));
}

export function handleExpSearchInput() {
  clearTimeout(expSearchTimer);
  expSearchTimer = setTimeout(renderExperimentList, 150);
}

export function handleExpFilterSubmit(e) { e.preventDefault(); renderExperimentList(); }

export function handleExpMoreClick() {
  state.expListLimit += EXP_PAGE_SIZE;
  renderExperimentList({ keepLimit: true });
}

export function handleExpResultFilterChange() {
  state.resultLimit = RESULT_PAGE_SIZE;
  renderExpResults(state.selectedExpId);
}

export function handleExpResultsMoreClick() {
  state.resultLimit = (state.resultLimit || RESULT_PAGE_SIZE) + RESULT_PAGE_SIZE;
  renderExpResults(state.selectedExpId);
}

export function handleExpCompareSelectChange() {
  if (state.selectedExpId) openExperimentDetail(state.selectedExpId);
}

let expSearchTimer;
export function sortExperimentResults(event) {
  const key = event.currentTarget.dataset.sort;
  const prev = state.resultSort || { key: "idx", dir: 1 };
  state.resultSort = { key, dir: prev.key === key ? -prev.dir : 1 };
  renderExpResults(state.selectedExpId);
}
