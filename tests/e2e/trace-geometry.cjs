const assert = require("node:assert/strict");

async function verifyGraph(page) {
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
      if (Math.abs(end.x - target.x + 3) > 0.1 || Math.abs(end.y - target.y - target.height / 2) > 0.1)
        failures.push("arrow misses target");
    }
    for (const label of svg.querySelectorAll("foreignObject")) {
      const box = label.getBBox();
      if (box.width < 150 || box.height < 36) failures.push("unreadable label");
    }
    return [...new Set(failures)];
  }));
  assert.deepEqual(failures, []);
}

module.exports = { verifyGraph };
