import { apiRequest, h, setStatus, shortModel } from "./browser.js";
import { loadOpenAIModels, modelCatalog, modelCatalogMessage } from "./playground.js";
import { parseStringLines } from "./overview.js";

/* 파이프라인 단계 편집기
 *
 * 설정은 고정 골격(파싱 → 청킹 계층 → 인덱스 → 질문 처리 → 검색 단계 → 후처리 → 문맥 → 프롬프트 → 생성 → 검증)이고,
 * 칸마다 서버에 등록된 연산자(/api/operators)를 골라 쌓는다. 연산자의 파라미터 폼은 연산자 JSON Schema 로 그린다.
 * 화면은 조합·순서·값만 바꾼다 (코드는 서버의 app/operators/*.py 에 있다).
 * 편집할 때마다 /api/config/resolve 로 검사해 어디가 왜 틀렸는지, 쓸 인덱스가 있는지 보여 준다.
 */

let opCatalog = null;

async function ensureOperators() {
  if (!opCatalog) opCatalog = await apiRequest("/operators");
  return opCatalog;
}

const opsFor = (slot) => (opCatalog?.operators || []).filter((o) => o.slot === slot);
const opInfo = (slot, name) => (opCatalog?.operators || []).find((o) => o.slot === slot && o.name === name);
const opLabel = (slot, name) => opInfo(slot, name)?.label || name;

const PART_META = {
  parse: { label: "파싱", slot: "parse", kind: "one" },
  chunking: { label: "청킹", slot: "chunk", kind: "levels" },
  indexes: { label: "인덱스", slot: "represent", kind: "indexes" },
  query: { label: "질문 처리", slot: "query", kind: "list" },
  retrieval: { label: "검색", slot: "retrieve", kind: "stages" },
  post: { label: "후처리", slot: "post", kind: "list" },
  context: { label: "문맥 구성", slot: "context", kind: "one" },
  prompt: { label: "프롬프트", slot: "prompt", kind: "one" },
  generation: { label: "답변 생성", slot: "generate", kind: "one" },
  validation: { label: "검증", slot: "validate", kind: "list" },
};
const OFFLINE_PARTS = ["parse", "chunking", "indexes"];
const ONLINE_PARTS = ["query", "retrieval", "post", "context", "prompt", "generation", "validation"];
const MODE_LABELS = { rag: "검색한 문맥으로 답변 (rag)", llm_only: "검색 없이 답변 (llm_only)", gold_context: "지정한 쪽으로 답변 (gold_context)" };

let peSeq = 0;
const peId = (p) => `pe-${p}-${++peSeq}`;

/** 스키마 기본값 (default_factory 는 스키마에 없으므로 서버가 채운다) */
function schemaDefaults(schema) {
  const out = {};
  for (const [k, prop] of Object.entries(schema?.properties || {})) if ("default" in prop) out[k] = structuredClone(prop.default);
  return out;
}

/** 연산자 하나를 한 줄로: '재귀 분할 600/100' 같은 요약 */
function stepShort(slot, step) {
  if (!step) return "없음";
  const p = step.params || {};
  const bits = [];
  if (p.size != null) bits.push(`${p.size}${p.overlap ? `/${p.overlap}` : ""}${p.unit === "tokens" ? "tok" : ""}`);
  if (p.level != null && slot === "chunk" && p.level) bits.push(`깊이 ${p.level}`);
  if (p.index) bits.push(p.index);
  if (p.top_k) bits.push(`top ${p.top_k}`);
  if (p.window) bits.push(`±${p.window}`);
  if (p.min_size) bits.push(`≥${p.min_size}`);
  if (p.k && slot === "fuse") bits.push(`k ${p.k}`);
  if (p.model && ["embed", "generate", "post", "represent"].includes(slot)) bits.push(shortModel(p.model));
  if (p.version) bits.push(p.version);
  return `${opLabel(slot, step.op)}${bits.length ? ` ${bits.join(" · ")}` : ""}`;
}

/** 설정 칸 하나의 요약 (접힌 상태에서도 한눈에) */
function partSummary(key, cfg) {
  if (!cfg) return "";
  switch (key) {
    case "parse": case "context": case "prompt": return stepShort(PART_META[key].slot, cfg[key]);
    case "generation": return `${stepShort("generate", cfg.generation)} · ${cfg.mode}`;
    case "chunking": return cfg.chunking.levels.map((lv) => `${lv.name}${lv.within ? `⊂${lv.within}` : ""}: ${lv.steps.map((s) => stepShort("chunk", s)).join(" → ")}`).join("  |  ");
    case "indexes": return cfg.indexes.map((ix) => `${ix.name}(${ix.level}) ${opLabel("represent", ix.represent.op)}${ix.embedder ? ` · ${shortModel(ix.embedder.params?.model || ix.embedder.op)}` : " · BM25 전용"}`).join("  |  ");
    case "retrieval": return cfg.retrieval.map((st) => `${st.name}${st.scope ? `(⊂${st.scope})` : ""}: ${st.retrievers.map((r) => `${r.op}:${r.params?.index}`).join("+")}${st.fuse ? ` ${st.fuse.op}` : ""} → ${st.top_k}`).join("  →  ");
    case "query": case "post": case "validation": {
      const list = cfg[key] || [];
      return list.length ? list.map((s) => stepShort(PART_META[key].slot, s)).join(" → ") : "없음";
    }
    default: return "";
  }
}

/* ---------------- 파라미터 폼 ---------------- */
function paramKind(prop) {
  const variants = prop.anyOf || [prop];
  const nullable = variants.some((v) => v.type === "null");
  const main = variants.find((v) => v.type !== "null") || prop;
  if (prop["x-ref"] || main["x-ref"]) return { kind: "ref", ref: prop["x-ref"] || main["x-ref"], nullable };
  if (main.enum || prop.enum) return { kind: "select", options: main.enum || prop.enum, nullable };
  if (main.type === "boolean") return { kind: "bool" };
  if (main.type === "integer" || main.type === "number") {
    return { kind: "number", integer: main.type === "integer", min: main.minimum, max: main.maximum, nullable };
  }
  if (main.type === "array") return { kind: "lines" };
  if (prop["x-widget"] === "textarea") return { kind: "textarea", nullable };
  return { kind: "text", nullable };
}

function syncEmbeddingDimension(form, schema, model) {
  const limits = schema["x-embedding-dimensions"];
  if (!limits) return;
  const spec = Object.hasOwn(limits, model) ? limits[model] : {};
  const input = form.querySelector("[data-embedding-dim]");
  const note = form.querySelector("[data-embedding-dimension-note]");
  if (input) {
    input.min = spec.fixed ?? spec.min ?? 1;
    input.max = spec.fixed ?? spec.max ?? "";
    input.disabled = spec.fixed != null;
    input.placeholder = spec.fixed != null ? String(spec.fixed)
      : spec.default ? `기본 ${spec.default}차원` : "비우면 모델 기본값";
    input.toggleAttribute("aria-invalid", !input.validity.valid);
  }
  note.textContent = spec.fixed != null
    ? [`출력 ${spec.fixed}차원 고정`, input ? "" : schema["x-embedding-dimension-note"]].filter(Boolean).join(" · ")
    : spec.max ? `출력 ${spec.min}~${spec.max}차원 · 기본 ${spec.default}차원`
      : schema["x-embedding-dimension-note"];
}

/** params 를 직접 고치는 폼. refs = {index: [...], level: [...]} */
function paramForm(schema, params, refs, onChange, modelKind = null, embeddingModel = null) {
  const props = Object.entries(schema?.properties || {});
  if (!props.length) return null;
  const dimensions = schema["x-embedding-dimensions"];
  const rows = props.map(([key, prop]) => {
    const k = paramKind(prop);
    const id = peId(key);
    const label = prop.title && prop.title.toLowerCase() !== key.replace(/_/g, " ") ? prop.title : key;
    const v = params[key] ?? prop.default;
    let input;
    const commit = (value) => {
      if (value === undefined) delete params[key];
      else params[key] = value;
      onChange(false);
    };
    if (k.kind === "bool") {
      input = h("input", { id, type: "checkbox" });
      input.checked = Boolean(v);
      input.addEventListener("change", () => commit(input.checked));
      return h("div", { class: "cfg-field cfg-bool" }, h("label", { class: "checkbox-label", for: id }, input, label),
        prop.description ? h("span", { class: "field-note", text: prop.description }) : null);
    }
    if (k.kind === "select" || k.kind === "ref") {
      const options = k.kind === "ref" ? (refs[k.ref] || []) : k.options;
      input = h("select", { id },
        k.nullable ? h("option", { value: "", text: k.ref === "level" ? "바로 위 부모" : "(기본값)" }) : null,
        ...options.map((o) => h("option", { value: o, text: o })));
      if (v != null && !options.includes(v)) input.append(h("option", { value: v, text: `${v} (없음)` }));
      input.value = v ?? "";
      input.addEventListener("change", () => commit(input.value === "" ? (k.nullable ? null : undefined) : input.value));
    } else if (k.kind === "number") {
      input = h("input", { id, type: "number", min: k.min, max: k.max, step: k.integer ? 1 : "any",
        placeholder: k.nullable ? "비우면 기본" : null, "data-embedding-dim": dimensions && key === "dim" ? "" : null });
      input.value = v ?? "";
      input.addEventListener("change", () => {
        const raw = input.value.trim();
        input.toggleAttribute("aria-invalid", !input.validity.valid);
        if (raw === "") return commit(k.nullable ? null : undefined);
        const n = Number(raw);
        commit(input.validity.valid ? n : raw);  // 서버가 잘못된 값의 이유를 알려 준다
      });
    } else if (k.kind === "lines") {
      input = h("textarea", { id, rows: 4, class: "mono", spellcheck: "false" });
      input.value = (v || []).map((x) => JSON.stringify(x)).join("\n");
      input.addEventListener("change", () => {
        try {
          commit(parseStringLines(input.value, label));
          input.removeAttribute("aria-invalid");
        } catch (err) {
          input.setAttribute("aria-invalid", "true");
          setStatus(input.closest(".pe")?.querySelector(".pe-status")?.id, err.message, "error");
        }
      });
    } else if (k.kind === "textarea") {
      input = h("textarea", { id, rows: 5, spellcheck: "false" });
      input.value = v ?? "";
      input.addEventListener("change", () => commit(input.value));
    } else {
      const modelList = key === "model" && modelKind;
      input = h("input", { id, type: "text", autocomplete: "off", spellcheck: "false",
        list: modelList ? `openai-${modelKind}-models` : null });
      input.value = v ?? "";
      input.addEventListener("change", () => {
        if (key === "model" && dimensions) {
          const form = input.closest(".pe-params");
          if (Object.hasOwn(dimensions, input.value) && dimensions[input.value].fixed != null && "dim" in params) {
            params.dim = null;
            form.querySelector("[data-embedding-dim]").value = "";
          }
          syncEmbeddingDimension(form, schema, input.value);
        }
        commit(input.value === "" && k.nullable ? null : input.value);
      });
      if (modelList) {
        input.addEventListener("focus", () => loadOpenAIModels());
        loadOpenAIModels();
      }
    }
    const range = k.kind === "number" && !(dimensions && key === "dim")
      ? k.max != null ? ` (${k.min ?? ""}~${k.max})` : k.min != null ? ` (${k.min} 이상)` : "" : "";
    return h("div", { class: `cfg-field ${["lines", "textarea"].includes(k.kind) ? "cfg-wide" : ""}` },
      h("label", { for: id, class: "cfg-label" }, `${label}${range}`), input,
      key === "model" && modelKind ? h("span", { class: "field-note", "data-model-catalog-note": modelKind,
        text: modelCatalogMessage(modelCatalog.data, modelKind), hidden: !modelCatalogMessage(modelCatalog.data, modelKind) }) : null,
      prop.description ? h("span", { class: "field-note", text: prop.description }) : null);
  });
  const form = h("div", { class: "cfg-grid pe-params" }, ...rows,
    dimensions ? h("p", { class: "field-note cfg-wide", "data-embedding-dimension-note": "" }) : null);
  if (dimensions) syncEmbeddingDimension(form, schema, embeddingModel ?? params.model ?? schema.properties.model?.default);
  return form;
}

function openaiModelKind(slot, op) {
  if (slot === "embed" && op === "openai") return "embedding";
  if ((slot === "generate" && op === "openai") || (slot === "represent" && op === "llm_summary")) return "generation";
  return null;
}

/* ---------------- 편집기 ---------------- */
function buildPipelineEditor(container, { parts, onChange = null, lockedParts = [], lockNote = "", open = [], scope = "all",
  indexVersion = null, validateOnChange = true } = {}) {
  let cfg = null;
  let locked = new Set(lockedParts);
  let note = lockNote;
  const openParts = new Set(open);
  const statusId = peId("status");
  let resolveTimer = 0;
  let resolveReq = 0;
  let lastResolved = null;
  let boundIndex = indexVersion;
  const listeners = [];

  const refs = () => ({
    index: (cfg?.indexes || []).map((ix) => ix.name),
    level: (cfg?.chunking?.levels || []).map((lv) => lv.name),
  });

  function changed(structural) {
    if (structural) render();
    else updateSummaries();
    clearTimeout(resolveTimer);
    if (validateOnChange) resolveTimer = setTimeout(() => resolveNow(structural), structural ? 0 : 350);
    onChange?.(cfg);
  }

  async function resolveNow(adopt) {
    const req = ++resolveReq;
    let res;
    try {
      res = await apiRequest("/config/resolve", { method: "POST", body: { config: cfg, scope, index_version: boundIndex || null } });
    } catch (err) {
      setStatus(statusId, err.message, "error");
      return null;
    }
    if (req !== resolveReq) return null;
    lastResolved = res;
    if (res.ok) {
      setStatus(statusId);
      if (adopt) {
        // 서버가 채운 기본값으로 화면을 맞춘다 (구조를 바꿨을 때만 — 입력 중 포커스를 뺏지 않게).
        // 이 편집기가 맡은 칸만 받는다 (다른 칸은 검사용으로 서버가 바꿨을 수 있다)
        for (const key of parts) cfg[key] = res.config[key];
        if (parts.includes("generation")) cfg.mode = res.config.mode;
        render();
      }
    } else {
      setStatus(statusId, `설정 오류 ${res.errors.length}개 · ${res.errors.join(" · ")}`, "error");
    }
    for (const fn of listeners) fn(res);
    return res;
  }

  const moveBtns = (list, i, rerender) => h("span", { class: "pe-move" },
    h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "↑", "aria-label": "위로", disabled: i === 0 || null,
      onclick: () => { [list[i - 1], list[i]] = [list[i], list[i - 1]]; rerender(); } }),
    h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "↓", "aria-label": "아래로", disabled: i === list.length - 1 || null,
      onclick: () => { [list[i + 1], list[i]] = [list[i], list[i + 1]]; rerender(); } }));

  /** 연산자 고르기 + 파라미터 */
  function stepEditor(slot, step, { onOpChange, allowNone = false, noneLabel = "없음", head = [] } = {}) {
    const id = peId("op");
    const sel = h("select", { id, class: "pe-op" },
      allowNone ? h("option", { value: "", text: noneLabel }) : null,
      ...opsFor(slot).map((o) => h("option", { value: o.name, text: o.label })));
    sel.value = step?.op || "";
    const info = step ? opInfo(slot, step.op) : null;
    sel.addEventListener("change", () => {
      const name = sel.value;
      onOpChange(name ? { op: name, params: schemaDefaults(opInfo(slot, name)?.schema) } : null);
      changed(true);
    });
    return h("div", { class: "pe-step-body" },
      h("div", { class: "pe-op-row" }, ...head.slice(0, 1), h("label", { for: id, class: "sr-only", text: `${SLOT_TITLE(slot)} 연산자` }), sel,
        info?.cache ? h("span", { class: "tag", text: "캐시됨", "data-tip": `캐시 정책: ${info.cache}` }) : null,
        ...head.slice(1)),
      info?.description ? h("p", { class: "field-note pe-desc", text: info.description }) : null,
      step && info ? paramForm(info.schema, step.params = step.params || {}, refs(), changed, openaiModelKind(slot, step.op)) : null);
  }

  const SLOT_TITLE = (slot) => opCatalog?.slots?.find((s) => s.slot === slot)?.label || slot;

  /** 순서 있는 연산자 목록 (질문 처리·청킹 단계·후처리·검증·검색기) */
  function stepList(slot, list, { min = 0, addLabel = "단계 추가", newStep = null } = {}) {
    const items = list.map((step, i) => h("li", { class: "pe-step" },
      stepEditor(slot, step, { onOpChange: (s) => { list[i] = s; }, head: [
        h("span", { class: "pe-step-no", text: String(i + 1) }),
        h("span", { class: "pe-spacer" }),
        moveBtns(list, i, () => changed(true)),
        h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "×", "aria-label": `${i + 1}번째 단계 빼기`,
          disabled: list.length <= min || null, onclick: () => { list.splice(i, 1); changed(true); } })] })));
    const addId = peId("add");
    const add = h("select", { id: addId, class: "pe-add" }, h("option", { value: "", text: `＋ ${addLabel}…` }),
      ...opsFor(slot).map((o) => h("option", { value: o.name, text: o.label })));
    add.addEventListener("change", () => {
      if (!add.value) return;
      const info = opInfo(slot, add.value);
      list.push(newStep ? newStep(add.value) : { op: add.value, params: schemaDefaults(info?.schema) });
      changed(true);
    });
    return h("div", { class: "pe-list" }, h("ol", { class: "pe-steps" }, ...items),
      h("label", { for: addId, class: "sr-only", text: addLabel }), add);
  }

  const uniqueName = (taken, base) => {
    if (!taken.includes(base)) return base;
    for (let n = 2; ; n += 1) if (!taken.includes(`${base}${n}`)) return `${base}${n}`;
  };

  function nameInput(obj, label, onRename) {
    const id = peId("name");
    const input = h("input", { id, type: "text", class: "mono pe-name", value: obj.name, pattern: "^[a-z][a-z0-9_]{0,23}$",
      spellcheck: "false", "aria-describedby": null });
    input.addEventListener("change", () => {
      const old = obj.name;
      obj.name = input.value.trim();
      onRename?.(old, obj.name);
      changed(true);
    });
    return h("label", { for: id, class: "pe-inline" }, `${label} `, input);
  }

  function renderLevels() {
    const levels = cfg.chunking.levels;
    const skipId = peId("skip");
    const skip = h("input", { id: skipId, type: "checkbox" });
    skip.checked = cfg.chunking.skip_front_matter !== false;
    skip.addEventListener("change", () => { cfg.chunking.skip_front_matter = skip.checked; changed(false); });
    const cards = levels.map((lv, i) => {
      const within = h("select", { id: peId("within") }, h("option", { value: "", text: "문서 전체" }),
        ...levels.slice(0, i).map((p) => h("option", { value: p.name, text: `${p.name} 안에서` })));
      within.value = lv.within || "";
      within.addEventListener("change", () => { lv.within = within.value || null; changed(true); });
      return h("li", { class: "pe-card" },
        h("div", { class: "pe-card-head" },
          h("strong", { text: `계층 ${i + 1}` }),
          nameInput(lv, "이름", (old, now) => {
            for (const o of levels) if (o.within === old) o.within = now;
            for (const ix of cfg.indexes) if (ix.level === old) ix.level = now;
          }),
          h("label", { class: "pe-inline", for: within.id }, "자를 범위 ", within),
          h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "계층 빼기", disabled: levels.length <= 1 || null,
            onclick: () => {
              const gone = levels.splice(i, 1)[0];
              for (const o of levels) if (o.within === gone.name) o.within = gone.within;
              cfg.indexes = cfg.indexes.filter((ix) => ix.level !== gone.name);
              if (!cfg.indexes.length) cfg.indexes.push({ name: "chunk", level: levels[levels.length - 1].name, represent: { op: "text", params: {} }, embedder: null });
              changed(true);
            } })),
        stepList("chunk", lv.steps, { min: 1, addLabel: "청킹 단계 추가" }));
    });
    return [
      h("label", { class: "checkbox-label", for: skipId }, skip, "표지·목차 쪽 빼기"),
      h("ol", { class: "pe-cards" }, ...cards),
      h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "＋ 하위 계층 추가 (부모 안에서 더 잘게)",
        onclick: () => {
          const parent = levels[levels.length - 1].name;
          levels.push({ name: uniqueName(levels.map((l) => l.name), "child"), within: parent,
            steps: [{ op: "recursive", params: { ...schemaDefaults(opInfo("chunk", "recursive")?.schema), size: 400, overlap: 80 } }] });
          changed(true);
        } }),
      h("p", { class: "field-note", text: "계층이 둘 이상이면 아래 계층의 청크는 부모 청크 안에서만 잘리고, 부모·자식 계보(parent_id ↔ child_ids)가 남습니다. 어느 계층을 색인할지는 '인덱스'에서 정합니다." }),
    ];
  }

  function renderIndexes() {
    const levelNames = cfg.chunking.levels.map((l) => l.name);
    const firstEmb = cfg.indexes.find((ix) => ix.embedder)?.embedder;
    const cards = cfg.indexes.map((ix, i) => {
      const lvSel = h("select", { id: peId("level") }, ...levelNames.map((n) => h("option", { value: n, text: n })));
      if (!levelNames.includes(ix.level)) lvSel.append(h("option", { value: ix.level, text: `${ix.level} (없음)` }));
      lvSel.value = ix.level;
      lvSel.addEventListener("change", () => { ix.level = lvSel.value; changed(true); });
      return h("li", { class: "pe-card" },
        h("div", { class: "pe-card-head" }, h("strong", { text: `인덱스 ${i + 1}` }),
          nameInput(ix, "이름", (old, now) => {
            for (const st of cfg.retrieval || []) for (const r of st.retrievers) if (r.params?.index === old) r.params.index = now;
          }),
          h("label", { class: "pe-inline", for: lvSel.id }, "색인할 계층 ", lvSel),
          h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "인덱스 빼기", disabled: cfg.indexes.length <= 1 || null,
            onclick: () => { cfg.indexes.splice(i, 1); changed(true); } })),
        h("div", { class: "pe-sub" }, h("h5", { text: "색인할 텍스트" }), stepEditor("represent", ix.represent, { onOpChange: (s) => { ix.represent = s; } })),
        h("div", { class: "pe-sub" }, h("h5", { text: "임베딩 (벡터 검색용)" }),
          stepEditor("embed", ix.embedder, { allowNone: true, noneLabel: "없음 · BM25 전용", onOpChange: (s) => { ix.embedder = s; } })));
    });
    return [h("ol", { class: "pe-cards" }, ...cards),
      h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "＋ 인덱스 추가",
        onclick: () => {
          cfg.indexes.push({ name: uniqueName(cfg.indexes.map((x) => x.name), cfg.chunking.levels[0].name === levelNames[levelNames.length - 1] ? "extra" : cfg.chunking.levels[0].name),
            level: levelNames[0], represent: { op: "lead", params: {} }, embedder: firstEmb ? structuredClone(firstEmb) : null });
          changed(true);
        } }),
      h("p", { class: "field-note", text: "한 인덱스 버전 안에 여러 인덱스를 둘 수 있습니다 (예: 부모 계층은 요약으로, 자식 계층은 본문으로). 벡터 차원은 모든 인덱스가 같아야 합니다." })];
  }

  function renderStages() {
    const stages = cfg.retrieval;
    const idxNames = cfg.indexes.map((x) => x.name);
    const cards = stages.map((st, i) => {
      const scope = h("select", { id: peId("scope") }, h("option", { value: "", text: "전체 인덱스에서" }),
        ...stages.slice(0, i).map((p) => h("option", { value: p.name, text: `'${p.name}' 결과 안에서` })));
      scope.value = st.scope || "";
      scope.addEventListener("change", () => { st.scope = scope.value || null; changed(true); });
      const topId = peId("topk");
      const top = h("input", { id: topId, type: "number", min: 1, max: 500, value: st.top_k, class: "narrow-input" });
      top.addEventListener("change", () => { st.top_k = Number(top.value); changed(false); });
      const mfId = peId("mf");
      const mf = h("input", { id: mfId, type: "checkbox" });
      mf.checked = st.use_model_filter !== false;
      mf.addEventListener("change", () => { st.use_model_filter = mf.checked; changed(false); });
      const fuseNeeded = st.retrievers.length > 1;
      return h("li", { class: "pe-card" },
        h("div", { class: "pe-card-head" }, h("strong", { text: `검색 ${i + 1}단계` }),
          nameInput(st, "이름", (old, now) => { for (const o of stages) if (o.scope === old) o.scope = now; }),
          h("label", { class: "pe-inline", for: scope.id }, "범위 ", scope),
          h("label", { class: "pe-inline", for: topId }, "Top-K ", top),
          h("label", { class: "checkbox-label", for: mfId }, mf, "모델명 필터"),
          moveBtns(stages, i, () => changed(true)),
          h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "단계 빼기", disabled: stages.length <= 1 || null,
            onclick: () => {
              const gone = stages.splice(i, 1)[0];
              for (const o of stages) if (o.scope === gone.name) o.scope = null;
              changed(true);
            } })),
        h("div", { class: "pe-sub" }, h("h5", { text: "검색기" }),
          stepList("retrieve", st.retrievers, { min: 1, addLabel: "검색기 추가",
            newStep: (op) => ({ op, params: { ...schemaDefaults(opInfo("retrieve", op)?.schema), index: st.retrievers[0]?.params?.index || idxNames[0] } }) })),
        fuseNeeded || st.fuse ? h("div", { class: "pe-sub" }, h("h5", { text: "융합 (검색기 결과 합치기)" }),
          stepEditor("fuse", st.fuse, { allowNone: !fuseNeeded, noneLabel: "없음", onOpChange: (s) => { st.fuse = s; } })) : null);
    });
    return [h("ol", { class: "pe-cards" }, ...cards),
      h("button", { type: "button", class: "btn btn-quiet btn-sm", text: "＋ 검색 단계 추가 (앞 단계 결과 안에서 다시 찾기)",
        onclick: () => {
          const prev = stages[stages.length - 1];
          const levelOrder = cfg.chunking.levels.map((l) => l.name);
          const leafIx = [...cfg.indexes].sort((a, b) => levelOrder.indexOf(b.level) - levelOrder.indexOf(a.level))[0];
          stages.push({ name: uniqueName(stages.map((s) => s.name), "fine"), scope: prev.name, top_k: 10, use_model_filter: true, fuse: null,
            retrievers: [{ op: leafIx?.embedder ? "dense" : "bm25", params: { index: leafIx?.name || idxNames[0] } }] });
          changed(true);
        } }),
      h("p", { class: "field-note", text: "단계가 둘 이상이면 뒤 단계는 '범위'로 고른 앞 단계의 결과(또는 그 부모·자식 청크) 안에서만 찾습니다. 예: 목차 인덱스로 섹션 3개를 고른 뒤 그 안의 작은 청크에서 찾기 (toc_routed)." })];
  }

  function renderPart(key) {
    const meta = PART_META[key];
    const isLocked = locked.has(key);
    let body;
    if (isLocked) body = [h("p", { class: "field-note", text: note || "이 칸은 고른 인덱스를 따릅니다." })];
    else if (meta.kind === "one") {
      body = [stepEditor(meta.slot, cfg[key], { onOpChange: (s) => { cfg[key] = s; } })];
      if (key === "generation") {
        const modeId = peId("mode");
        const mode = h("select", { id: modeId }, ...Object.entries(MODE_LABELS).map(([v, t]) => h("option", { value: v, text: t })));
        mode.value = cfg.mode || "rag";
        mode.addEventListener("change", () => { cfg.mode = mode.value; changed(false); });
        body.unshift(h("label", { class: "pe-inline", for: modeId }, "생성 모드 ", mode));
      }
    } else if (meta.kind === "list") body = [stepList(meta.slot, cfg[key], { addLabel: `${meta.label} 단계 추가` })];
    else if (meta.kind === "levels") body = renderLevels();
    else if (meta.kind === "indexes") body = renderIndexes();
    else body = renderStages();
    if (parts.length === 1) return h("div", { class: "pe-part pe-solo", "data-part": key }, h("div", { class: "pe-part-body" }, ...body));
    const det = h("details", { class: `pe-part ${isLocked ? "is-locked" : ""}`, "data-part": key },
      h("summary", {}, h("span", { class: "pe-part-label", text: meta.label }),
        h("span", { class: "pe-part-sum", text: partSummary(key, cfg) }),
        isLocked ? h("span", { class: "tag", text: "인덱스 따름" }) : null),
      h("div", { class: "pe-part-body" }, ...body));
    det.open = openParts.has(key);
    det.addEventListener("toggle", () => (det.open ? openParts.add(key) : openParts.delete(key)));
    return det;
  }

  function flowStrip() {
    return h("ol", { class: "pe-flow", "aria-label": "파이프라인 흐름" }, ...parts.map((key) => h("li", { class: locked.has(key) ? "is-locked" : "" },
      h("button", { type: "button", class: "pe-flow-btn", "data-tip": partSummary(key, cfg),
        onclick: () => {
          const d = container.querySelector(`.pe-part[data-part="${key}"]`);
          if (d) { d.open = true; d.scrollIntoView({ block: "nearest" }); d.querySelector("summary")?.focus(); }
        } }, h("span", { class: "pe-flow-label", text: PART_META[key].label }),
        h("span", { class: "pe-flow-sum", text: shortFlow(key) })))));
  }

  function shortFlow(key) {
    if (!cfg) return "";
    if (key === "chunking") return `${cfg.chunking.levels.length}계층`;
    if (key === "indexes") return `${cfg.indexes.length}개`;
    if (key === "retrieval") return cfg.retrieval.map((s) => s.retrievers.map((r) => r.op).join("+")).join(" → ");
    if (["query", "post", "validation"].includes(key)) return cfg[key].length ? cfg[key].map((s) => s.op).join("·") : "없음";
    if (key === "generation") return cfg.generation?.op;
    return cfg[key]?.op || "";
  }

  function updateSummaries() {
    for (const d of container.querySelectorAll(".pe-part")) {
      const s = d.querySelector(".pe-part-sum");
      if (s) s.textContent = partSummary(d.dataset.part, cfg);
    }
    const strip = container.querySelector(".pe-flow");
    if (strip) strip.replaceWith(flowStrip());
  }

  function render() {
    if (!cfg) return;
    const focusedId = document.activeElement?.id;
    container.replaceChildren(h("div", { class: "pe" }, parts.length > 1 ? flowStrip() : null, ...parts.map(renderPart),
      h("p", { id: statusId, class: "status-text pe-status", role: "status" })));
    if (lastResolved && !lastResolved.ok) setStatus(statusId, `설정 오류 · ${lastResolved.errors.join(" · ")}`, "error");
    if (focusedId) document.getElementById(focusedId)?.focus();
  }

  return {
    set(next, { resolve = true } = {}) {
      cfg = structuredClone(next);
      lastResolved = null;
      render();
      if (resolve) resolveNow(false);
    },
    get: () => structuredClone(cfg),
    raw: () => cfg,
    lock(keys, text = "") {
      locked = new Set(keys);
      note = text;
      render();
    },
    resolve: () => resolveNow(false),
    bindIndex(iv) { boundIndex = iv; },
    lastResult: () => lastResolved,
    onResolved(fn) { listeners.push(fn); },
    openPart(key) { openParts.add(key); render(); },
  };
}

/* ---------------- 프리셋 ---------------- */
async function loadPresets(baseCfg) {
  return apiRequest("/config/presets", { method: "POST", body: { config: baseCfg || {} } });
}

function presetSelect(selectEl, presets, onPick) {
  selectEl.replaceChildren(h("option", { value: "", text: "구조 프리셋 적용…" }),
    ...presets.map((p) => h("option", { value: p.id, text: p.label, title: p.description })));
  selectEl.onchange = () => {
    const p = presets.find((x) => x.id === selectEl.value);
    selectEl.value = "";
    if (p) onPick(p);
  };
}

export { OFFLINE_PARTS, ONLINE_PARTS, buildPipelineEditor, ensureOperators, loadPresets, opInfo, opLabel, openaiModelKind, opsFor, paramForm, partSummary, presetSelect, schemaDefaults, stepShort };
