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

  await step('ux2 W3: failed card has one status and padded primary solution', async () => {
    await go('jobs');
    await page.getByRole('group',{name:'상태',exact:true}).getByRole('button',{name:'멈춤',exact:true}).click();
    const card=page.locator('.job-card').first();
    await expect(card).toBeVisible();
    await expect(card.locator('.job-state')).toHaveText('멈춤');
    assert.equal((await card.innerText()).match(/멈춤/g)?.length,1,'one status per card');
    for(const width of [1440,900,390]) {
      await page.setViewportSize({width,height:1000});
      const panel=card.locator('.error-box'),solution=panel.locator('a.btn-primary');
      const box=await panel.boundingBox(),button=await solution.boundingBox();
      assert.ok(button.x>=box.x+12 && button.x+button.width<=box.x+box.width-12,'solution must fit inside padded cause box');
      assert.ok(button.y>=box.y+12 && button.y+button.height<=box.y+box.height-12,'cause box must contain the solution vertically');
      await expect(card.getByRole('link',{name:'다시 실행할 단계 열기'})).not.toHaveClass(/btn-primary/);
      const edges=await card.evaluate(node=>{const s=getComputedStyle(node);return {left:parseFloat(s.borderLeftWidth),top:parseFloat(s.borderTopWidth)};});
      assert.ok(edges.left>=4 && edges.top<=1,'line identity belongs on the left edge');
    }
    await page.setViewportSize({width:1440,height:1000});
    await page.getByRole('group',{name:'상태',exact:true}).getByRole('button',{name:'전체 상태',exact:true}).click();
  });

  await step('ux2 W4: latest local result and matching unique map legend', async () => {
    const free=await api('get','/data/versions/embedding?status=done&free_only=true&limit=1');
    await go('embedding');
    const view=page.locator('.latest-embedding');
    if(free.records.length) {
      await expect(view.getByRole('combobox',{name:'눈으로 볼 결과'})).toHaveValue(`${free.records[0].kind}:${free.records[0].record_id}`);
      await expect(view.locator('.learning-model-note')).toContainText('비용 없이');
    } else await expect(view.locator('.learning-model-note')).toContainText('비용을 확인');
    await expect(view.locator('.meaning-point').first()).toBeVisible();
    const keys=await view.locator('.meaning-legend li').evaluateAll(items=>items.map(item=>{
      const key=item.querySelector('svg').firstElementChild,point=[...item.closest('.meaning-map').querySelectorAll('.meaning-point')].find(point=>point.dataset.document===item.dataset.document);
      return {legend:getComputedStyle(key).fill,point:getComputedStyle(point).fill,shape:point.dataset.shape};
    }));
    for(const key of keys)assert.equal(key.legend,key.point,'legend and point colours must match');
    assert.equal(new Set(keys.slice(0,4).map(key=>key.shape)).size,Math.min(4,keys.length));
    assert.equal(new Set(keys.slice(0,4).map(key=>key.point)).size,Math.min(4,keys.length));
    await expect(page.locator('.version-card > .version-alias')).toHaveCount(0);
    await expect(page.locator('.page-tools > summary')).toHaveText('색인 공유 도구');
  });

}

module.exports = { uxRound2Scenarios };
