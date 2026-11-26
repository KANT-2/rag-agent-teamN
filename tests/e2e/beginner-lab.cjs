const assert = require('node:assert/strict');
const { expect } = require('playwright/test');
const { assertExperimentFits } = require('./experiment-geometry.cjs');
async function beginnerScenarios({ page, step, go, api, config, poll }) {
  await step('layout: no shift on navigation', async () => {
    // A fresh tab exercises cold API loads even when the rest of the suite visited every page.
    if(!(await api('get','/experiments')).length) await api('post','/experiments',{name:'레이아웃용 실험',dataset:'smoke',config,enqueue:false});
    for(const emptyExperiments of [false,true]) {
    const probe = await page.context().newPage();
    await probe.route('**/api/**', async route => {
      const url=new URL(route.request().url());
      if(emptyExperiments && ['/api/experiments','/api/experiment-notes'].includes(url.pathname)) {
        await new Promise(resolve=>setTimeout(resolve,350));
        await route.fulfill({json:[]});return;
      }
      const response = await route.fetch();
      await new Promise(resolve => setTimeout(resolve,350));
      await route.fulfill({ response });
    });
    try {
      await probe.goto(new URL('/',process.env.E2E_URL).href);
      await expect(probe.locator('#home-title')).toBeVisible();
      await probe.waitForLoadState('networkidle');
      await probe.evaluate(() => document.fonts.ready);
      await probe.evaluate(() => {
        window.navigationShifts = [];
        window.shiftObserver = new PerformanceObserver(list => {
          // Include hadRecentInput: menu clicks must not hide regressions.
          window.navigationShifts.push(...list.getEntries().map(e => ({value:e.value,time:e.startTime,input:e.hadRecentInput,sources:e.sources.map(source=>source.node?.className || source.node?.nodeName)})));
        });
        window.shiftObserver.observe({type:'layout-shift',buffered:false});
      });
      const x = await probe.locator('nav.top-nav a').evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().x));
      const shellPosition=await probe.locator('.main-col').evaluate(node=>{const r=node.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width};});
      const headerPosition=await probe.locator('.top-bar').boundingBox();
      const routes = ['rag-work','pdf','chunking','embedding','retrieval','experiments','traces','jobs','submission','settings','home'];
      for (const route of [...routes,...routes]) {
        const selector = ['chunking','embedding','retrieval'].includes(route) ? '#main-content > div:not([hidden]) .data-nav' : route === 'settings' ? '.top-account' : '.top-nav';
        await probe.evaluate(() => { window.shiftObserver.takeRecords(); window.navigationShifts = []; });
        await probe.locator(`${selector} a[href="${route === 'home' ? '/' : '/'+route}"]`).click();
        const before = route === 'experiments' && !emptyExperiments ? await probe.locator('#exp-search').evaluate(node=>{const rect=node.getBoundingClientRect();return {x:rect.x,y:rect.y,width:rect.width,height:rect.height};}) : null;
        const steady=route==='retrieval' ? '#view-retrieval .catalog-results' : route==='traces' ? '#view-traces .list-count' : null;
        const steadyBefore=steady ? await probe.locator(steady).boundingBox() : null;
        await probe.waitForTimeout(3000);
        if(before) {
          const after=await probe.locator('#exp-search').boundingBox();
          assert.ok(Math.abs(before.y-after.y)<.5,'experiment search must stay in place as the queue loads');

        }
        assert.deepEqual(await probe.locator('.main-col').evaluate(node=>{const r=node.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width};}),shellPosition,'shared body position must never move');
        assert.deepEqual(await probe.locator('.top-bar').boundingBox(),headerPosition,'shared header bounds must never change');
        if(steadyBefore)assert.ok(Math.abs((await probe.locator(steady).boundingBox()).y-steadyBefore.y)<.5,`${route}: loaded content must keep its top position`);
        await expect(probe.locator('.data-nav:visible')).toHaveCount(['pdf','chunking','embedding','retrieval'].includes(route) ? 1 : 0);
        if(route==='experiments') {
          assert.equal(await probe.locator('#view-experiments .experiment-load-boundary').getAttribute('aria-busy'),'false','real experiment content must be revealed within the measurement window');
          await assertExperimentFits(probe);
          if(emptyExperiments)await expect(probe.getByRole('region',{name:'첫 비교 안내',exact:true})).toBeVisible();
          else {
            await expect(probe.locator('#exp-note')).toBeVisible();
            await expect(probe.locator('#exp-summary-grid')).toBeVisible();
          }
        }
        const shifts = await probe.evaluate(() => window.navigationShifts);
        assert.ok(shifts.reduce((sum,e) => sum+e.value,0) < .001, `${route}: ${JSON.stringify(shifts)}`);
        assert.deepEqual(await probe.locator('nav.top-nav a').evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().x)),x,route);
      }
      await probe.evaluate(() => window.shiftObserver.disconnect());
    } finally { await probe.close(); }
    }
  });
  await step('beginner: default work journey, failure station and resume', async () => {
    await go('rag-work');
    await expect(page.locator('#work-source input:checked')).toHaveCount(1);
    await expect(page.locator('#work-source')).toContainText('쪽 · 예상');
    await page.locator('#work-name').fill('처음부터 끝까지 연습');
    await page.locator('#work-create-submit').click();
    await expect(page.locator('#work-run-defaults')).toBeEnabled();
    const id = new URL(page.url()).searchParams.get('work');
    const failure = `**/api/rag-work/${id}/steps/parse/start`;
    await page.route(failure,route => route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'PDF fixture failure'})}));
    await page.locator('#work-run-defaults').click();
    await expect(page.locator('.default-run-progress')).toContainText('문서 읽기역에서 멈췄어요');
    assert.deepEqual((await api('get',`/rag-work/${id}`)).completed,[]);
    await page.unroute(failure);
    await page.getByRole('button',{name:'남은 단계 다시 실행',exact:true}).click();
    const work = await poll(() => api('get',`/rag-work/${id}`),w => w.completed.includes('validation'));
    await expect(page.locator('.default-run-progress')).toContainText('모든 역을 지나 답이 도착했어요');
    await expect(page.locator('#work-result')).toContainText('답이 도착했어요');
    assert.ok(work.completed.includes('embed'));
    const stops = await page.locator('.work-map a').allTextContents();
    assert.ok(stops[11].includes('답 쓰기') && stops[12].includes('근거 확인'));
    await go(`rag-work?work=${id}&stage=dense`);
    await expect(page.locator('details').filter({has:page.locator('summary', {hasText:'최근 답변 실행 결과'})})).toHaveAttribute('open','');
  });
  await step('beginner: new experiment three-step wizard', async () => {
    await go('experiments');
    await page.locator('#exp-new').click();
    const root=page.getByRole('dialog',{name:'새 실험',exact:true});
    await expect(root.locator('#exp-wizard-heading')).toContainText('1/3');
    await root.getByRole('button',{name:/조각 크기 400자와 900자/}).click();
    await root.locator('#exp-wizard-next').click();
    await expect(root.locator('#exp-wizard-heading')).toContainText('2/3');
    await root.locator('#exp-new-dataset').selectOption('smoke');
    await expect(root.locator('#exp-new-dataset option:checked')).toContainText('질문 2개');
    await root.locator('#exp-wizard-next').click();
    await expect(root.locator('#exp-wizard-heading')).toContainText('3/3');
    await expect(root.locator('#exp-plan-preview')).toContainText('조각 나누기');
    await expect(root.locator('#exp-new-owner')).toHaveCount(0);
    await expect(root.locator('details').filter({hasText:'목적과 예상 결과 기록하기'})).not.toHaveAttribute('open');
    const submitted=page.waitForRequest(request => new URL(request.url()).pathname === '/api/experiments/plan' && request.method() === 'POST');
    await root.locator('#exp-new-name').fill('첫 조각 크기 비교');
    await root.locator('#exp-new-submit').click();
    const body=(await submitted).postDataJSON();
    assert.equal(body.a.chunking,'builtin:chunk400'); assert.equal(body.change.value,'builtin:chunk900');
    await page.waitForURL(/exp=/);
    const id=new URL(page.url()).searchParams.get('exp');
    await poll(() => api('get',`/experiments/${id}`),value => value.experiment.status === 'done');
    await page.locator('#exp-refresh').click();
    await expect(page.locator('.metric-story')).toContainText('정답 쪽을 5위 안에 찾았어요');
  });
  await step('beginner: searchable glossary, keyboard tooltip and tour replay', async () => {
    await go('home');
    await page.getByRole('button',{name:'용어',exact:true}).click();
    const panel=page.getByRole('dialog',{name:'용어 사전'});
    await panel.getByRole('searchbox',{name:'용어 찾기'}).fill('MRR');
    await expect(panel.locator('dt')).toHaveCount(1);
    await expect(panel.locator('dt')).toContainText('MRR@10');
    await page.keyboard.press('Escape');
    await expect(panel).not.toBeVisible();
    await expect(page.getByRole('button',{name:'용어',exact:true})).toBeFocused();
    await go('pdf');
    const term=page.locator('#view-pdf .stage-intro .glossary-term').first();
    await page.locator('#view-pdf .page-head button').focus();
    // The four data stations precede the glossary term in the real Tab order.
    for(const station of await page.locator('#view-pdf .data-nav a').all()) {
      await page.keyboard.press('Tab');
      await expect(station).toBeFocused();
    }
    // Terms inside a hidden (lineage-unavailable) strip are not in the Tab order.
    for(const word of await page.locator('#view-pdf .flow-strip .glossary-term:visible').all()) {
      await page.keyboard.press('Tab');
      await expect(word).toBeFocused();
    }
    await page.keyboard.press('Tab');
    await expect(term).toBeFocused(); await expect(page.getByRole('tooltip')).toContainText('PDF에서 글과 표를 꺼내요');
    await term.hover(); await expect(page.getByRole('tooltip')).toBeVisible();
    await page.getByRole('button',{name:'용어',exact:true}).click();
    await panel.getByRole('button',{name:'처음 둘러보기 다시 보기'}).click();
    await expect(page.locator('.beginner-tour')).toContainText('1/3');
    await page.getByRole('button',{name:'다음 안내',exact:true}).click();
    await expect(page.locator('.beginner-tour')).toContainText('2/3');
    await page.getByRole('button',{name:'다음 안내',exact:true}).click();
    await expect(page.locator('.beginner-tour')).toContainText('3/3');
    await page.getByRole('button',{name:'둘러보기 닫기',exact:true}).click();
    await expect(page.locator('.beginner-tour')).toHaveCount(0);
  });
}
module.exports = { beginnerScenarios };
