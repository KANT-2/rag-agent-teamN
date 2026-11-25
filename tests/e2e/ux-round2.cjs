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
  await step('ux2 W2: queue badge reserves space and full nicknames fit', async () => {
    for (const width of [1440,900]) {
      await page.setViewportSize({width,height:1000});
      const name=page.locator('.my-nickname > span:last-child');
      await expect(name).toBeVisible();
      const fits=await name.evaluate(node=>node.scrollWidth<=node.clientWidth+1 && getComputedStyle(node).textOverflow!=='ellipsis');
      assert.ok(fits,`nickname must remain readable at ${width}px`);
    }
    await page.setViewportSize({width:1440,height:1000});
    let count=0;
    const route=route=>route.fulfill({json:{running:count,queued:0,failed:count?2:0}});
    await page.route('**/api/jobs/summary',route);
    try {
      await go('jobs'); await page.reload();
      await expect(page.locator('.top-nav .nav-job-count')).toHaveText('0');
      const positions=()=>page.locator('.top-nav a').evaluateAll(nodes=>nodes.map(node=>node.getBoundingClientRect().x));
      const before=await positions();count=123;
      await page.locator('#view-jobs').getByRole('button',{name:'상태 새로고침',exact:true}).click();
      await expect(page.locator('.top-nav .nav-job-count')).toHaveText('99+');
      await expect(page.locator('.top-nav a[href="/jobs"]')).toHaveAttribute('aria-label',/진행 중 123개, 멈춘 작업 2개/);
      await expect(page.locator('.top-nav .nav-job-alert')).toHaveAttribute('data-failed','true');
      assert.deepEqual(await positions(),before,'badge changes must not move menu links');
      await expect(page.locator('.top-account .job-badge')).toHaveCount(0);
    } finally {
      await page.unroute('**/api/jobs/summary',route);
      await page.locator('#view-jobs').getByRole('button',{name:'상태 새로고침',exact:true}).click();
    }
  });

}

module.exports = { uxRound2Scenarios };
