const assert = require('node:assert/strict');
const { expect } = require('playwright/test');

async function uxRound2Scenarios({ page, step, go, api }) {
  await step('ux2 W1: daily number labels do not overlap and totals show their period', async () => {
    await page.setViewportSize({ width:1440, height:1000 });
    await go('home');
    await page.evaluate(() => document.fonts.ready);
    const label = await page.locator('.horizontal-map .arrival-period').boundingBox();
    const number = await page.locator('.horizontal-map .arrival-count').boundingBox();
    assert.ok(label.y + label.height + 8 <= number.y, 'daily label must leave room above the large number');
    await expect(page.locator('#arrivals-title')).toContainText('전체 기간');
  });
}

module.exports = { uxRound2Scenarios };
