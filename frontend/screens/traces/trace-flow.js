import { stageKind } from "../../lib/labels.js";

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

export function traceTotalNames(stages) {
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
    const path = new Set([...seen, n]);
    const d = Math.max(-1, ...[...deps.get(n)].map((p) => visit(p, path))) + 1;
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
  const edges = names.flatMap((n) => [...deps.get(n)].map((d) => [d, n])).filter(([from, to]) => {
    // Keep the recorded dependencies, but omit a direct arrow when another path already explains it.
    const reaches = (node, target, seen = new Set()) => {
      if (node === target) return true;
      if (seen.has(node)) return false;
      seen.add(node);
      return [...deps.get(node)].some((parent) => reaches(parent, target, seen));
    };
    if (reaches(from, to)) return true; // A cycle cannot be reduced as a DAG.
    return ![...deps.get(to)].some((parent) => parent !== from && reaches(parent, from));
  });
  return { root, nodes, edges, grouped: new Set(), recorded: true };
}

export function traceFlow(stages, totals) {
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
