/** Compact wrapped ranks; connections use separate ports and avoid node bodies. */
export function graphLayout(flow, width) {
  const nodeW = 128, nodeH = 70, gap = 36, pad = 16;
  const cols = Math.max(1, ...flow.nodes.map((node) => node.col + 1));
  const w = Math.max(width, nodeW + pad * 2);
  const capacity = Math.ceil(cols / Math.ceil(cols / Math.max(1, Math.floor((w - pad * 2 + gap) / (nodeW + gap)))));
  const bands = Array.from({ length: Math.ceil(cols / capacity) }, () => ({ height: nodeH }));
  const ranks = new Map();
  for (const node of flow.nodes) {
    if (!ranks.has(node.col)) ranks.set(node.col, []);
    ranks.get(node.col).push(node);
  }
  for (const [col, nodes] of ranks) {
    nodes.sort((a, b) => {
      const row = (n) => typeof n.row === "number" ? n.row : n.row === "top" ? 0 : n.row === "bottom" ? 2 : 1;
      return row(a) - row(b);
    });
    bands[Math.floor(col / capacity)].height = Math.max(bands[Math.floor(col / capacity)].height, nodes.length * (nodeH + 18) - 18);
  }
  let h = pad;
  for (const band of bands) { band.y = h; h += band.height + 44; }
  h += pad - 44;
  const left = (w - (capacity * (nodeW + gap) - gap)) / 2;
  const positions = new Map();
  for (const [col, nodes] of ranks) {
    const band = Math.floor(col / capacity), slot = col % capacity;
    const x = left + (band % 2 ? capacity - 1 - slot : slot) * (nodeW + gap);
    nodes.forEach((node, row) => positions.set(node.code, {
      x, y: bands[band].y + (bands[band].height - (nodes.length * (nodeH + 18) - 18)) / 2 + row * (nodeH + 18), band,
    }));
  }
  const ports = new Map();
  const connections = flow.edges.map(([from, to]) => {
    const a = positions.get(from), b = positions.get(to);
    const vertical = a.band !== b.band;
    const direction = b.x >= a.x ? 1 : -1;
    const sourceSide = vertical && ![...positions.values()].some((p) => p.band === a.band && p.x === a.x && p.y > a.y)
      ? "bottom" : direction > 0 ? "right" : "left";
    const targetSide = vertical && ![...positions.values()].some((p) => p.band === b.band && p.x === b.x && p.y < b.y)
      ? "top" : direction > 0 ? "left" : "right";
    const edge = { from, to, sourceSide, targetSide };
    for (const [code, side, end] of [[from, sourceSide, "start"], [to, targetSide, "end"]]) {
      const key = `${code}/${side}`;
      if (!ports.has(key)) ports.set(key, []);
      ports.get(key).push({ edge, end });
    }
    return edge;
  });
  for (const [key, entries] of ports) {
    const [code, side] = key.split(/\/(?=[^/]+$)/), p = positions.get(code);
    entries.sort((a, b) => {
      const otherA = positions.get(a.end === "start" ? a.edge.to : a.edge.from);
      const otherB = positions.get(b.end === "start" ? b.edge.to : b.edge.from);
      return side === "top" || side === "bottom" ? otherA.x - otherB.x : otherA.y - otherB.y;
    });
    entries.forEach(({ edge, end }, i) => {
      const along = (i + 1) / (entries.length + 1);
      const x = side === "left" ? p.x : side === "right" ? p.x + nodeW : p.x + 14 + along * (nodeW - 28);
      const y = side === "top" ? p.y : side === "bottom" ? p.y + nodeH : p.y + 14 + along * (nodeH - 28);
      const dx = side === "left" ? -1 : side === "right" ? 1 : 0;
      const dy = side === "top" ? -1 : side === "bottom" ? 1 : 0;
      edge[end] = { x: x + (end === "end" ? dx * 3 : 0), y: y + (end === "end" ? dy * 3 : 0) };
      edge[`${end}Anchor`] = { x: x + dx * 12, y: y + dy * 12 };
    });
  }
  const boxes = [...positions.values()].map((p) => ({ x: p.x - 3, y: p.y - 3, right: p.x + nodeW + 3, bottom: p.y + nodeH + 3 }));
  const xs = new Set([4, w - 4]), ys = new Set([4, h - 4]);
  for (const p of positions.values()) {
    [p.x - 12, p.x + nodeW + 12].forEach((x) => xs.add(x));
    [p.y - 12, p.y + nodeH + 12].forEach((y) => ys.add(y));
  }
  for (const edge of connections) for (const key of ["startAnchor", "endAnchor"]) { xs.add(edge[key].x); ys.add(edge[key].y); }
  const xGrid = [...xs].sort((a, b) => a - b), yGrid = [...ys].sort((a, b) => a - b);
  const occupied = [];
  const edges = connections.map((edge) => {
    const route = routeEdge(edge.startAnchor, edge.endAnchor, xGrid, yGrid, boxes, occupied);
    const points = [edge.start, ...route, edge.end];
    for (let i = 1; i < route.length; i++) occupied.push([route[i - 1], route[i]]);
    return { from: edge.from, to: edge.to, d: roundedPath(points) };
  });
  return { w, h, nodeW, nodeH, positions, edges };
}

function routeEdge(start, end, xs, ys, boxes, occupied) {
  const open = [{ x: xs.indexOf(start.x), y: ys.indexOf(start.y), axis: "", cost: 0, score: 0, parent: null }];
  const costs = new Map();
  while (open.length) {
    open.sort((a, b) => b.score - a.score);
    const current = open.pop();
    const point = { x: xs[current.x], y: ys[current.y] };
    if (point.x === end.x && point.y === end.y) {
      const path = [];
      for (let item = current; item; item = item.parent) path.push({ x: xs[item.x], y: ys[item.y] });
      return path.reverse();
    }
    for (const [dx, dy, axis] of [[-1, 0, "x"], [1, 0, "x"], [0, -1, "y"], [0, 1, "y"]]) {
      const x = current.x + dx, y = current.y + dy;
      if (x < 0 || x >= xs.length || y < 0 || y >= ys.length) continue;
      const next = { x: xs[x], y: ys[y] };
      if (boxes.some((box) => axis === "x"
        ? point.y > box.y && point.y < box.bottom && Math.max(point.x, next.x) > box.x && Math.min(point.x, next.x) < box.right
        : point.x > box.x && point.x < box.right && Math.max(point.y, next.y) > box.y && Math.min(point.y, next.y) < box.bottom)) continue;
      const distance = Math.abs(next.x - point.x) + Math.abs(next.y - point.y);
      const overlap = occupied.some(([a, b]) => axis === "x"
        ? a.y === b.y && a.y === point.y && Math.min(Math.max(a.x, b.x), Math.max(point.x, next.x)) > Math.max(Math.min(a.x, b.x), Math.min(point.x, next.x))
        : a.x === b.x && a.x === point.x && Math.min(Math.max(a.y, b.y), Math.max(point.y, next.y)) > Math.max(Math.min(a.y, b.y), Math.min(point.y, next.y)));
      const cost = current.cost + distance * (overlap ? 2 : 1) + (current.axis && current.axis !== axis ? 12 : 0);
      const key = `${x},${y},${axis}`;
      if (cost >= (costs.get(key) ?? Infinity)) continue;
      costs.set(key, cost);
      open.push({ x, y, axis, cost, score: cost + Math.abs(next.x - end.x) + Math.abs(next.y - end.y), parent: current });
    }
  }
  throw new Error("Trace connection has no route");
}

function roundedPath(points) {
  const path = points.filter((p, i) => !i || p.x !== points[i - 1].x || p.y !== points[i - 1].y);
  const corners = path.filter((p, i) => !i || i === path.length - 1
    || (p.x - path[i - 1].x) * (path[i + 1].y - p.y) !== (p.y - path[i - 1].y) * (path[i + 1].x - p.x));
  let d = `M${corners[0].x},${corners[0].y}`;
  for (let i = 1; i < corners.length - 1; i++) {
    const a = corners[i - 1], b = corners[i], c = corners[i + 1];
    const before = Math.abs(b.x - a.x) + Math.abs(b.y - a.y), after = Math.abs(c.x - b.x) + Math.abs(c.y - b.y);
    const radius = Math.min(5, before / 2, after / 2);
    d += ` L${b.x + (a.x - b.x) * radius / before},${b.y + (a.y - b.y) * radius / before}`;
    d += ` Q${b.x},${b.y} ${b.x + (c.x - b.x) * radius / after},${b.y + (c.y - b.y) * radius / after}`;
  }
  const end = corners.at(-1);
  return `${d} L${end.x},${end.y}`;
}
