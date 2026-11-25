const assert = require('node:assert/strict');
async function beginnerScenarios({ page, step, go, api, config, poll }) {
  await step('layout: no shift on navigation', async () => {
    await go('home');
    // Fonts may load before the navigation measurement begins.
    await page.evaluate(() => document.fonts.ready);
    await page.evaluate(() => {
      window.navigationShifts = [];
      window.shiftObserver = new PerformanceObserver(list => {
        // Include hadRecentInput entries: menu clicks must not hide regressions.
        window.navigationShifts.push(...list.getEntries().map(e => ({ value:e.value, time:e.startTime, input:e.hadRecentInput })));
      });
      window.shiftObserver.observe({type:'layout-shift', buffered:false});
    });
    const x = await page.locator('nav.top-nav a').evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().x));
    for (const route of ['rag-work','pdf','chunking','embedding','retrieval','experiments','traces','submission','settings','home']) {
      await page.evaluate(() => { window.shiftObserver.takeRecords(); window.navigationShifts = []; });
      const selector = ['chunking','embedding','retrieval'].includes(route) ? '.data-nav' : route === 'settings' ? '.top-account' : '.top-nav';
      // Return to data preparation to exercise each actual submenu link.
      if (selector === '.data-nav' && !(await page.locator('.data-nav').count())) {
        await page.locator('.top-nav a[href="/pdf"]').click();
        await page.waitForTimeout(3000);
        await page.evaluate(() => { window.shiftObserver.takeRecords(); window.navigationShifts = []; });
      }
      await page.locator(`${selector} a[href="${route === 'home' ? '/' : '/'+route}"]`).click();
      await page.waitForTimeout(3000);
      const shifts = await page.evaluate(() => window.navigationShifts);
      assert.ok(shifts.reduce((sum,e) => sum+e.value,0) < .001, `${route}: ${JSON.stringify(shifts)}`);
      assert.deepEqual(await page.locator('nav.top-nav a').evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().x)), x, route);
    }
    await page.evaluate(() => window.shiftObserver.disconnect());
  });
}
module.exports = { beginnerScenarios };
