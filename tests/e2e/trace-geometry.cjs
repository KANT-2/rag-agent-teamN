const assert = require("node:assert/strict");

async function verifyGraph(page) {
  const { expect } = require("playwright/test");
  await expect.poll(() => page.locator(".trace-graph").evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  const failures = await page.locator(".trace-graph svg").evaluateAll((graphs) => graphs.flatMap((svg) => {
    const failures = [];
    const boxes = [...svg.querySelectorAll(".trace-node")].map((node) => ({ code: node.dataset.code, rect: node.querySelector("rect").getBBox() }));
    for (const edge of svg.querySelectorAll(".edge")) {
      const marker = document.getElementById(edge.getAttribute("marker-end").slice(5, -1));
      if (!marker || !svg.contains(marker)) failures.push("missing arrow marker");
      const length = edge.getTotalLength();
      for (let distance = 2; distance < length; distance += 2) {
        const point = edge.getPointAtLength(distance);
        if (point.x < 0 || point.y < 0 || point.x > svg.width.baseVal.value || point.y > svg.height.baseVal.value)
          failures.push(`${edge.dataset.from} → ${edge.dataset.to}: clipped`);
        for (const { code, rect } of boxes) {
          if (code === edge.dataset.from || code === edge.dataset.to) continue;
          if (point.x > rect.x && point.x < rect.x + rect.width && point.y > rect.y && point.y < rect.y + rect.height)
            failures.push(`${edge.dataset.from} → ${edge.dataset.to}: crosses ${code}`);
        }
      }
      const end = edge.getPointAtLength(length);
      const target = boxes.find((box) => box.code === edge.dataset.to).rect;
      const horizontal = end.y > target.y && end.y < target.y + target.height
        && (Math.abs(end.x - target.x + 3) < 0.1 || Math.abs(end.x - target.x - target.width - 3) < 0.1);
      const vertical = end.x > target.x && end.x < target.x + target.width
        && (Math.abs(end.y - target.y + 3) < 0.1 || Math.abs(end.y - target.y - target.height - 3) < 0.1);
      if (!horizontal && !vertical)
        failures.push("arrow misses target");
    }
    for (const label of svg.querySelectorAll("foreignObject")) {
      const box = label.getBBox();
      if (box.width < 110 || box.height < 36) failures.push("unreadable label");
    }
    const edges = [...svg.querySelectorAll(".edge")];
    const reaches = (from, to, ignored, seen = new Set()) => {
      if (from === to) return true;
      if (seen.has(from)) return false;
      seen.add(from);
      return edges.some((edge) => edge !== ignored && edge.dataset.from === from && reaches(edge.dataset.to, to, ignored, seen));
    };
    for (const edge of edges) if (reaches(edge.dataset.from, edge.dataset.to, edge)) failures.push("redundant direct arrow");
    return [...new Set(failures)];
  }));
  assert.deepEqual(failures, []);
}

module.exports = { verifyGraph };
