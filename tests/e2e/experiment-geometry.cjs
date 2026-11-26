const assert = require('node:assert/strict');
const { expect } = require('playwright/test');

/** Tables may scroll inside their wrappers; the detail and its sections must fit. */
async function assertExperimentFits(page) {
  const view = page.locator('#view-experiments');
  await expect(view.locator('.experiment-load-boundary')).toHaveAttribute('aria-busy', 'false');
  const failures = await view.evaluate(view => {
    const failures = [];
    const detail = view.querySelector('.detail-pane');
    const outer = view.getBoundingClientRect();
    const bounds = detail.getBoundingClientRect();
    if (bounds.left < outer.left - 1 || bounds.right > outer.right + 1)
      failures.push(`detail outside main content: ${bounds.left}..${bounds.right}, content ${outer.left}..${outer.right}`);
    for (const node of [detail, ...detail.querySelectorAll('.experiment-load-boundary, .experiment-live, .experiment-live > *, .table-wrap')]) {
      const rect = node.getBoundingClientRect();
      if (rect.left < bounds.left - 1 || rect.right > bounds.right + 1)
        failures.push(`${node.id || node.className}: ${rect.left}..${rect.right} outside detail ${bounds.left}..${bounds.right}`);
    }
    if (detail.scrollWidth > detail.clientWidth + 1)
      failures.push(`detail overflows: ${detail.scrollWidth} > ${detail.clientWidth}`);
    for (const wrap of detail.querySelectorAll('.table-wrap')) {
      if (wrap.scrollWidth <= wrap.clientWidth + 1) continue;
      if (!['auto', 'scroll'].includes(getComputedStyle(wrap).overflowX))
        failures.push('wide table must scroll inside its wrapper');
      const previous = wrap.scrollLeft;
      wrap.scrollLeft = wrap.scrollWidth;
      if (wrap.scrollLeft < 1) failures.push('wide table cannot scroll to its right columns');
      wrap.scrollLeft = previous;
    }
    return failures;
  });
  assert.deepEqual(failures, [], `experiment detail must fit at ${page.viewportSize().width}px`);
}

/** Use a real click after checking the whole button can be brought into view. */
async function clickReachable(button) {
  await button.scrollIntoViewIfNeeded();
  await expect(button).toBeInViewport({ ratio: 1 });
  await button.click();
}

module.exports = { assertExperimentFits, clickReachable };
