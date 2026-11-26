const assert = require('node:assert/strict');
const { expect } = require('playwright/test');
const { verifyGraph } = require('./trace-geometry.cjs');

async function uxRound2Scenarios({ page, step, go, api }) {
  await step('ux2 W1: daily number labels do not overlap and totals show their period', async () => {
    await page.setViewportSize({ width:1440, height:1000 });
    await go('home');
    await page.evaluate(() => document.fonts.ready);
    const label = await page.locator('.horizontal-map .arrival-period').boundingBox();
    const number = await page.locator('.horizontal-map .arrival-count').boundingBox();
    assert.ok(label.y + label.height + 8 <= number.y, 'daily label must leave room above the large number');
    await expect(page.locator('#arrivals-title')).toHaveText('최근 도착한 답');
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
    let summary={running:0,queued:0,failed:0};
    const route=route=>route.fulfill({json:summary});
    await page.route('**/api/jobs/summary',route);
    try {
      await go('jobs'); await page.reload();
      const badge=page.locator('.top-nav .nav-job-count'),link=page.locator('.top-nav a[href="/jobs"]');
      await expect(badge).toHaveAttribute('data-state','idle');
      await expect(badge).toBeHidden();
      const positions=()=>page.locator('.top-nav a').evaluateAll(nodes=>nodes.map(node=>node.getBoundingClientRect().x));
      const before=await positions();
      for(const state of [
        {counts:{running:123,queued:0,failed:0,my_unacknowledged_failed:0},text:'',state:'idle',label:/내 멈춘 작업 0개/},
        {counts:{running:123,queued:0,failed:2,my_unacknowledged_failed:2},text:'2',state:'failed',label:/내 멈춘 작업 2개/},
        {counts:{running:0,queued:0,failed:7,my_unacknowledged_failed:7},text:'7',state:'failed',label:/내 멈춘 작업 7개/},
        {counts:{running:0,queued:0,failed:0},text:'',state:'idle',label:/내 멈춘 작업 0개/},
      ]) {
        summary=state.counts;
        await page.locator('#view-jobs').getByRole('button',{name:'상태 새로고침',exact:true}).click();
        await expect(badge).toHaveAttribute('data-state',state.state);
        await expect(badge).toHaveText(state.text);
        await expect(link).toHaveAttribute('aria-label',state.label);
        if(state.state==='idle') await expect(badge).toBeHidden();
        else await expect(badge).toBeVisible();
        if(state.state==='failed') assert.equal(await badge.evaluate(node=>getComputedStyle(node).backgroundColor),'rgb(210, 59, 59)');
        assert.deepEqual(await positions(),before,'all badge states must keep menu link coordinates');
      }
      await expect(page.locator('.top-account .job-badge')).toHaveCount(0);
      const spacing=await page.locator('.top-account').evaluate(node=>{
        const nickname=node.querySelector('.my-nickname').getBoundingClientRect(),settings=node.querySelector('a').getBoundingClientRect();
        return settings.x-nickname.right;
      });
      assert.ok(spacing<=12,'settings and nickname should stay grouped');
      assert.ok(await page.locator('.top-nav a').first().evaluate(node=>parseFloat(getComputedStyle(node).fontSize)>=15));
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
    const freeAll=await api('get','/data/versions/embedding?status=done&free_only=true&limit=100');
    const free={records:freeAll.records.filter(record=>!record.providers?.includes('hash') && !/^hash(?:-|$)/i.test(record.model || '')).slice(0,1)};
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
    await expect(page.locator('#view-embedding .page-head').getByRole('button',{name:'공유 인덱스 만들기',exact:true})).toBeVisible();
  });

  await step('ux2 W5: submission states and copy buttons stay inside controls', async () => {
    const response=await page.request.post('/test-only/transit-fixture');
    assert.ok(response.ok(),await response.text());
    const fixture=await response.json();
    try {
      await go('submission');
      await page.locator('#view-submission').getByRole('button',{name:'상태 새로고침',exact:true}).click();
      const steps=page.locator('.submission-step');
      await expect(steps.nth(2)).toHaveAttribute('data-state','current');
      assert.deepEqual(await steps.evaluateAll(nodes=>nodes.map(node=>node.dataset.state)),['done','done','current','waiting']);
      await expect(steps.nth(0).locator('.submission-step-icon')).toHaveText('✓');
      await expect(steps.nth(1).locator('.submission-step-icon')).toHaveText('✓');
      const colours=await steps.locator('.submission-step-icon').evaluateAll(nodes=>nodes.map(node=>getComputedStyle(node).borderColor));
      assert.equal(new Set(colours).size,3,'completed, current and waiting need distinct styling');
      await page.getByRole('button',{name:/^3\. 값 복사/}).click();
      for(const width of [1440,900,390]) {
        await page.setViewportSize({width,height:1000});
        for(const control of await steps.nth(2).locator('.submission-copy-control').all()) {
          const input=await control.locator('input,textarea').boundingBox(),button=await control.getByRole('button').boundingBox();
          assert.ok(button.x>=input.x+4 && button.x+button.width<=input.x+input.width-4,`copy button must fit horizontally at ${width}px`);
          assert.ok(button.y>=input.y+4 && button.y+button.height<=input.y+input.height-4,`copy button must fit vertically at ${width}px`);
          assert.ok(button.height>=44,'copy button must remain touchable');
        }
        const ready=steps.nth(2).getByRole('button',{name:'Portal에 값을 붙여 넣었어요',exact:true});
        await expect(ready).toHaveClass(/btn-primary/);
        const button=await ready.boundingBox(),body=await steps.nth(2).locator('.submission-step-body').boundingBox();
        assert.ok(button.width<body.width-8 && button.width<=360,'confirmation should have a natural, bounded width');
      }
    } finally {
      await api('post',`/submissions/${fixture.submission_id}/finish`,{portal_evaluation_completed:true});
      await page.setViewportSize({width:1440,height:1000});
    }
  });

  await step('ux2 W6: trace tabs are compact and tracks stay connected at three widths', async () => {
    await go('traces');
    await page.locator('.file-list[aria-label="실행 기록 목록"] button').first().click();
    await expect(page.locator('#trace-graph')).toBeVisible();
    try {
      for(const width of [1440,900,390]) {
        await page.setViewportSize({width,height:1000});
        await verifyGraph(page);
        const row=page.locator('.trace-tabs-row');
        await expect(row.getByRole('link')).toHaveCount(0);
        const tabs=await row.getByRole('tablist').boundingBox();
        assert.ok(tabs.x>=0 && tabs.x+tabs.width<=width,'trace tabs fit the viewport');
        const buttons=await row.getByRole('tab').all();
        await expect(row.getByRole('tab')).toHaveCount(2);
        let right=tabs.x;
        for(const button of buttons) {
          const box=await button.boundingBox();
          assert.ok(box.x>=right && box.x+box.width<=tabs.x+tabs.width && box.height>0,'tabs stay in one row without overlap');
          right=box.x+box.width;
        }
        await expect(page.locator('#trace-graph')).not.toContainText('숫자 순서대로');
      }
    } finally { await page.setViewportSize({width:1440,height:1000}); }
  });

  await step('ux2 W7: mobile header avoids repeated title and sheet fits the usable viewport', async () => {
    await page.setViewportSize({width:390,height:844});
    try {
      await go('traces');
      await expect(page.locator('.mobile-route-menu')).toHaveText('메뉴');
      await expect(page.getByRole('heading',{name:'실행 기록',exact:true,level:1})).toHaveCount(1);
      const trigger=page.getByRole('button',{name:'메뉴',exact:true});
      await trigger.click();
      const menu=page.getByRole('dialog',{name:'화면 메뉴',exact:true});
      await expect(menu).toBeVisible();
      await menu.evaluate(node=>Promise.all(node.getAnimations().map(animation=>animation.finished)));
      const box=await menu.boundingBox(),viewport=await page.evaluate(()=>({width:document.documentElement.clientWidth,height:innerHeight}));
      assert.ok(box.x>=12 && box.x+box.width<=viewport.width-12,'sheet borders must fit inside the scrollbar gutter');
      assert.ok(box.y>=12 && box.y+box.height<=viewport.height-12,'sheet must leave top and bottom safety space');
      const links=menu.getByRole('link');
      await expect(links).toHaveCount(8);
      for(const link of await links.all()) {
        const item=await link.boundingBox();
        assert.ok(item.height>=44,'navigation touch targets are at least 44px');
        assert.ok(item.x>=box.x && item.x+item.width<=box.x+box.width,'every link must fit within the sheet');
        await expect(link).toBeInViewport({ratio:1});
      }
      await page.keyboard.press('Escape');
      await expect(menu).toHaveCount(0);
      await expect(trigger).toBeFocused();
    } finally { await page.setViewportSize({width:1440,height:1000}); }
  });

  await step('ux2 W8: document hint disappears on load and miniature tracks cross station centres', async () => {
    const probe=await page.context().newPage();
    let release;
    const gate=new Promise(resolve=>{release=resolve;});
    try {
      await probe.route('**/api/rag-work/catalog',async route=>{
        const response=await route.fetch();
        await gate;
        await route.fulfill({response});
      });
      await probe.goto('/rag-work');
      const hint=probe.getByText('문서 목록을 불러오고 있어요.',{exact:true});
      await expect(hint).toBeVisible();
      await expect(probe.locator('.work-create-scope')).toBeHidden();
      release();
      await expect(probe.locator('.work-create-scope')).toBeVisible();
      await expect(hint).toHaveCount(0);
      for(const width of [1440,900,390]) {
        await probe.setViewportSize({width,height:1000});
        const offsets=await probe.locator('.mini-journey li').evaluateAll(nodes=>nodes.map(node=>{
          const ring=node.querySelector('.station-symbol').getBoundingClientRect(),line=getComputedStyle(node,'::before');
          const transform=line.transform==='none'?0:new DOMMatrixReadOnly(line.transform).m42;
          const centre=node.getBoundingClientRect().y+parseFloat(line.top)+parseFloat(line.height)/2+transform;
          return Math.abs(centre-(ring.y+ring.height/2));
        }));
        assert.ok(offsets.length>=5 && offsets.every(offset=>offset<0.5),`track must cross every station centre at ${width}px`);
      }
    } finally { release(); await probe.close(); }
  });

}

module.exports = { uxRound2Scenarios };
