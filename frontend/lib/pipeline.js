import { helpCopy, operatorName } from "./help-copy.js";
/**
 * 파이프라인 설정 다루기 (화면용 순수 함수).
 * 설정 = 고정 골격 + 칸마다 연산자 {op, params}. 연산자 목록과 파라미터 스키마는 서버(/api/operators)가 준다.
 */
import { shortModel } from "./format.js";

/** 편집기의 칸: 설정 키 → (연산자 칸, 모양). 이름은 labels.js 의 PART_LABELS */
export const PARTS = {
  parse: { slot: "parse", kind: "one" },
  chunking: { slot: "chunk", kind: "levels" },
  indexes: { slot: "represent", kind: "indexes" },
  query: { slot: "query", kind: "list" },
  retrieval: { slot: "retrieve", kind: "stages" },
  post: { slot: "post", kind: "list" },
  context: { slot: "context", kind: "one" },
  prompt: { slot: "prompt", kind: "one" },
  generation: { slot: "generate", kind: "one" },
  validation: { slot: "validate", kind: "list" },
};
export const OFFLINE_PARTS = ["parse", "chunking", "indexes"];
export const NAME_PATTERN = "^[a-z][a-z0-9_]{0,23}$";

/** 연산자 목록 도우미: ops.forSlot("post"), ops.info("embed", "openai"), ops.label("post", "mmr") */
export function operatorIndex(catalog) {
  const all = (catalog?.operators || []).map(item => ({ ...item, label:operatorName(item.name,item.label), description:helpCopy(item.description) }));
  const info = (slot, name) => all.find((o) => o.slot === slot && o.name === name);
  return {
    forSlot: (slot) => all.filter((o) => o.slot === slot),
    info,
    label: (slot, name) => info(slot, name)?.label || name,
    slotLabel: (slot) => catalog?.slots?.find((s) => s.slot === slot)?.label || slot,
  };
}

/** 스키마 기본값 (default_factory 처럼 스키마에 없는 기본값은 서버가 채운다) */
export function schemaDefaults(schema) {
  const out = {};
  for (const [key, prop] of Object.entries(schema?.properties || {})) {
    if ("default" in prop) out[key] = structuredClone(prop.default);
  }
  return out;
}

export function newStep(ops, slot, name) {
  return name ? { op: name, params: schemaDefaults(ops.info(slot, name)?.schema) } : null;
}

/** 파라미터 입력 모양: bool · select · ref(인덱스·계층 이름) · number · lines(문자열 목록) · textarea · text */
export function paramKind(prop) {
  const variants = prop.anyOf || [prop];
  const nullable = variants.some((v) => v.type === "null");
  const main = variants.find((v) => v.type !== "null") || prop;
  const ref = prop["x-ref"] || main["x-ref"];
  if (ref) return { kind: "ref", ref, nullable };
  if (main.enum || prop.enum) return { kind: "select", options: main.enum || prop.enum, nullable };
  if (main.type === "boolean") return { kind: "bool" };
  if (main.type === "integer" || main.type === "number") {
    return { kind: "number", integer: main.type === "integer", min: main.minimum, max: main.maximum, nullable };
  }
  if (prop["x-widget"] === "json") return { kind: "json", nullable };
  if (main.type === "array") return { kind: "lines" };
  if (prop["x-widget"] === "textarea") return { kind: "textarea", nullable };
  return { kind: "text", nullable };
}

/** 모델 이름 입력에 OpenAI 모델 후보를 붙일지: generation | embedding | null */
export function openaiModelKind(slot, op) {
  if (slot === "embed" && op === "openai") return "embedding";
  if ((slot === "generate" && op === "openai") || (slot === "represent" && op === "llm_summary")) return "generation";
  return null;
}

/** 문자열 목록(구분자 등): 한 줄에 하나, 따옴표로 감싼 JSON 문자열 ("\n" 같은 글자를 적을 수 있게) */
export function parseStringLines(text, label) {
  const out = [];
  for (const [i, line] of text.split("\n").entries()) {
    if (!line.trim()) continue;
    let value;
    try {
      value = JSON.parse(line.trim());
    } catch {
      value = undefined;
    }
    if (typeof value !== "string") throw new Error(`${label} ${i + 1}번째 줄: 따옴표로 감싼 문자열로 적으세요 (예: "\\n").`);
    out.push(value);
  }
  return out;
}

/** 연산자 하나를 한 줄로: '재귀 분할 600/100' */
export function stepShort(ops, slot, step) {
  if (!step) return "없음";
  const p = step.params || {};
  const bits = [];
  if (p.size != null) bits.push(`${p.size}${p.overlap ? `/${p.overlap}` : ""}${p.unit === "tokens" ? "tok" : ""}`);
  if (slot === "chunk" && p.depth) bits.push(`깊이 ${p.depth}`);
  if (p.index) bits.push(p.index);
  if (p.top_k) bits.push(`top ${p.top_k}`);
  if (p.window) bits.push(`±${p.window}`);
  if (p.min_size) bits.push(`≥${p.min_size}`);
  if (p.k && slot === "fuse") bits.push(`k ${p.k}`);
  if (p.model && ["embed", "generate", "post", "represent"].includes(slot)) bits.push(shortModel(p.model));
  if (p.version) bits.push(p.version);
  return `${ops.label(slot, step.op)}${bits.length ? ` ${bits.join(" · ")}` : ""}`;
}

/** 칸 하나의 요약 (접힌 상태에서도 한눈에) */
export function partSummary(ops, key, cfg) {
  if (!cfg) return "";
  const slot = PARTS[key].slot;
  switch (key) {
    case "parse": case "context": case "prompt": return stepShort(ops, slot, cfg[key]);
    case "generation": return `${stepShort(ops, "generate", cfg.generation)} · ${cfg.mode}`;
    case "chunking": return cfg.chunking.levels.map((lv) => `${lv.name}${lv.within ? `⊂${lv.within}` : ""}: `
      + lv.steps.map((s) => stepShort(ops, "chunk", s)).join(" → ")).join("  |  ");
    case "indexes": return cfg.indexes.map((ix) => `${ix.name}(${ix.level}) ${ops.label("represent", ix.represent.op)}`
      + (ix.embedder ? ` · ${shortModel(ix.embedder.params?.model || ix.embedder.op)}` : " · BM25 전용")).join("  |  ");
    case "retrieval": return cfg.retrieval.map((st) => `${st.name}${st.scope ? `(⊂${st.scope})` : ""}: `
      + `${st.retrievers.map((r) => `${r.op}:${r.params?.index}`).join("+")}${st.fuse ? ` ${st.fuse.op}` : ""} → ${st.top_k}`).join("  →  ");
    default: {
      const list = cfg[key] || [];
      return list.length ? list.map((s) => stepShort(ops, slot, s)).join(" → ") : "없음";
    }
  }
}

/** 흐름 표시줄의 아주 짧은 요약 */
export function flowSummary(key, cfg) {
  if (!cfg) return "";
  if (key === "chunking") return `${cfg.chunking.levels.length}계층`;
  if (key === "indexes") return `${cfg.indexes.length}개`;
  if (key === "retrieval") return cfg.retrieval.map((s) => s.retrievers.map((r) => r.op).join("+")).join(" → ");
  if (["query", "post", "validation"].includes(key)) return cfg[key].length ? cfg[key].map((s) => s.op).join("·") : "없음";
  return cfg[key]?.op || "";
}

export function uniqueName(taken, base) {
  if (!taken.includes(base)) return base;
  for (let n = 2; ; n += 1) if (!taken.includes(`${base}${n}`)) return `${base}${n}`;
}
