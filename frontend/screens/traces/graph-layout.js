/** Keep nodes readable and route connections across skipped columns above the nodes. */
export function graphLayout(flow, width) {
  const nodeW = 172, nodeH = 82, gap = 48, pad = 32;
  const cols = Math.max(1, ...flow.nodes.map((item) => item.col + 1));
  const w = Math.max(width, cols * nodeW + (cols - 1) * gap + pad * 2);
  const slot = cols > 1 ? (w - pad * 2 - nodeW) / (cols - 1) : 0;
  const byCode = new Map(flow.nodes.map((item) => [item.code, item]));
  const detours = flow.edges.filter(([from, to]) => byCode.get(to).col - byCode.get(from).col !== 1);
  const top = pad + detours.length * 18;
  const rows = flow.recorded ? Math.max(1, ...flow.nodes.map((item) => item.rows))
    : flow.nodes.some((item) => item.row !== "mid") ? 2 : 1;
  const bottom = top + (rows - 1) * (nodeH + 24);
  const h = bottom + nodeH + pad;
  const positions = new Map(flow.nodes.map((item) => [item.code, {
    x: pad + item.col * slot,
    y: typeof item.row === "number" ? top + ((rows - item.rows) / 2 + item.row) * (nodeH + 24)
      : item.row === "top" ? top : item.row === "bottom" ? bottom : (top + bottom) / 2,
  }]));
  const edges = flow.edges.map(([from, to]) => {
    const a = positions.get(from), b = positions.get(to);
    const x1 = a.x + nodeW, y1 = a.y + nodeH / 2;
    const x2 = b.x - 3, y2 = b.y + nodeH / 2;
    const lane = detours.findIndex(([a, b]) => a === from && b === to);
    const mid = (x1 + x2) / 2;
    const d = lane < 0 ? `M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`
      : `M${x1},${y1} H${x1 + 10} Q${x1 + 18},${y1} ${x1 + 18},${y1 - 8}`
        + ` V${pad + lane * 18 + 8} Q${x1 + 18},${pad + lane * 18} ${x1 + 26},${pad + lane * 18}`
        + ` H${x2 - 26} Q${x2 - 18},${pad + lane * 18} ${x2 - 18},${pad + lane * 18 + 8}`
        + ` V${y2 - 8} Q${x2 - 18},${y2} ${x2 - 10},${y2} H${x2}`;
    return { from, to, d };
  });
  return { w, h, nodeW, nodeH, positions, edges };
}
