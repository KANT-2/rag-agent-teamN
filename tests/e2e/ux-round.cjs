const {selectLearningFixture,openVersionDetails}=require('./review-helpers.cjs');
const assert=require('node:assert/strict');
const {expect}=require('playwright/test');
async function uxScenarios({page,step,go,api}) {
  await step('ux: all manuals quick start, optional practice and automatic name',async()=>{
    await go('rag-work');
    const catalog=await api('get','/rag-work/catalog');
    const smallest=[...catalog.document_info].sort((a,b)=>(a.page_count??Infinity)-(b.page_count??Infinity) || a.bytes-b.bytes)[0];
    await expect(page.locator('.mini-journey').first()).toBeVisible();
    await page.locator('#work-quick-start').click();
    await page.waitForURL(/work=/);
    const work=await api('get','/rag-work/'+new URL(page.url()).searchParams.get('work'));
    assert.deepEqual([...work.source_files].sort(),catalog.document_info.map(doc=>doc.filename).sort());
    assert.ok(work.name && !/^[0-9a-f]{12,}$/.test(work.name));
  });
  await step('ux: unknown gold has one notice and station details start closed',async()=>{
    // Use the suite's hash index: a cold sentence-transformer can still be loading
    // while the old assertion is already waiting for an arrival in five seconds.
    const seeded=await page.request.post('/test-only/transit-fixture');
    assert.ok(seeded.ok(),await seeded.text());
    const fixture=await seeded.json();
    try {
      await go('home');
      await page.reload();
      const before=await api('get','/overview');
      await expect(page.locator('#home-route')).toContainText('팀 기본 설정으로 찾아요');
      await page.getByRole('button',{name:/^공식 제출 \d/}).click();
      await page.locator('#home-question').fill('UX 판정 없는 새 질문 2718');
      const posted=page.waitForResponse(response=>new URL(response.url()).pathname==='/api/rag-work' && response.request().method()==='POST');
      await page.getByRole('button',{name:'질문하기',exact:true}).click();
      const response=await posted,result=await response.json();
      assert.ok(response.ok() && !result.error,JSON.stringify(result));
      assert.ok(result.trace_id,'a real query trace must have been saved');
      const manual=page.getByRole('button',{name:/^직접 물어본 것/});
      await expect(manual).toHaveAttribute('aria-pressed','true');
      await expect(manual).toHaveText(`직접 물어본 것 ${before.arrival_counts.manual+1}`);
      assert.equal((await api('get','/overview')).arrival_counts.manual,before.arrival_counts.manual+1);
      const arrived=page.locator('.arrival-row').filter({hasText:'UX 판정 없는 새 질문 2718'});
      await expect(arrived).toBeVisible();
      await arrived.click();
      const card=page.locator('.trace-answer-card');
      await expect(card).toContainText('정답 데이터에 없어 맞았는지 판정하지 않아요');
      await expect(page.locator('.trace-diagnosis')).toHaveCount(0);
      await expect(page.locator('#trace-stage-detail')).toHaveCount(0);
      assert.equal(await page.locator('.trace-question').count(),1);
      await page.locator('.trace-node').first().click();
      await expect(page.locator('.trace-readable-output')).toBeVisible();
      await expect(page.locator('.trace-stage-extra')).not.toHaveAttribute('open');
    } finally {await api('post',`/submissions/${fixture.submission_id}/finish`,{portal_evaluation_completed:true});}
  });
  await step('ux: empty comparison has recommendations instead of filters',async()=>{
    const probe=await page.context().newPage();
    try {
      await probe.route('**/api/**',route=>new URL(route.request().url()).pathname==='/api/experiments' && route.request().method()==='GET'?route.fulfill({json:[]}):route.continue());
      await probe.goto('/experiments');
      await expect(probe.locator('.experiment-welcome')).toBeVisible();
      await expect(probe.locator('#exp-search')).toBeHidden();
      await expect(probe.locator('.starter-cards article')).toHaveCount(2);
      await expect(probe.locator('.starter-cards article').first()).toContainText('작은 조각이 잘 찾는지');
      await expect(probe.locator('.starter-cards article').nth(1)).toContainText('정확한 단어도 함께 찾으면');
      await probe.getByRole('button',{name:'조각 크기 400자와 900자 이 비교 만들기',exact:true}).click();
      const dialog=probe.getByRole('dialog',{name:'새 실험',exact:true});
      await expect(dialog.locator('#exp-new-stage')).toHaveValue('chunking');
      await expect(dialog.locator('#exp-new-value-search')).toHaveValue('조각 900자');
    } finally {await probe.close();}
  });
  await step('ux: mobile menu exposes every destination and returns focus',async()=>{
    await page.setViewportSize({width:390,height:844});
    try {
      for(const [path,label] of [['jobs','작업 큐'],['traces','실행 기록'],['experiments','비교 실험'],['submission','공식 제출'],['pdf','데이터 준비'],['rag-work','단계별로 만들기'],['home','노선도']]) {
        const menuButton=page.getByRole('button',{name:'메뉴',exact:true});
        assert.ok((await menuButton.boundingBox()).height>=44);
        await menuButton.click();
        const menu=page.getByRole('dialog',{name:'화면 메뉴',exact:true});
        await expect(menu.getByRole('link')).toHaveCount(8);
        await menu.getByRole('link',{name:label==='작업 큐'?/^작업 큐,/:label,exact:label!=='작업 큐'}).click();
        await page.waitForURL(path==='home'?/\/$/:new RegExp('/'+path+'$'));
        await expect(menu).toHaveCount(0);
        await expect(page.locator('.mobile-route-menu')).toHaveText('메뉴');
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      }
      await page.getByRole('button',{name:'메뉴',exact:true}).click();
      await page.keyboard.press('Escape');
      await expect(page.getByRole('button',{name:'메뉴',exact:true})).toBeFocused();
    } finally {await page.setViewportSize({width:1440,height:1000});}
  });
  await step('ux: consistent inner headings and no horizontal page overflow at three widths',async()=>{
    try {
      for(const width of [1440,900,390]) {
        await page.setViewportSize({width,height:1000});
        for(const view of ['rag-work','pdf','chunking','embedding','retrieval','experiments','traces','jobs','submission','settings','artifacts']) {
          await go(view);
          const heading=page.locator('h1:visible');
          await expect(heading).toHaveCount(1);
          assert.equal((await heading.boundingBox()).height,32,view+' uses the shared title line');
          assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),`${view} at ${width}px overflows`);
          const primary=page.locator('#main-content > div:not([hidden]) .page-head .btn-primary');
          await expect(primary).toHaveCount(1);
          const action=await primary.boundingBox();
          assert.ok(action.height>=44,'primary action has a touch target');
          assert.ok(action.x>=0 && action.x+action.width<=width,view+' primary action must be reachable');
        }
      }
    } finally {await page.setViewportSize({width:1440,height:1000});}
  });
  await step('ux: version cards, date chips and latest embedding on arrival',async()=>{
    for(const view of ['pdf','chunking','embedding','retrieval']) {
      await go(view);
      const root=page.locator('#view-'+view);
      await expect(root.getByRole('searchbox',{name:'버전 검색',exact:true})).toBeVisible();
      assert.equal(await root.locator('input[type="date"]').count(),0);
      const card=root.locator('.version-card').first();
      if(await card.count()) {
        assert.ok(!/idx_[a-z0-9]+/.test(await card.innerText()),'index IDs belong in technical details');
        const detail=await openVersionDetails(card);
        await expect(detail.locator('.version-technical')).not.toHaveAttribute('open');
        await detail.locator('.version-technical > summary').click();
        await expect(detail.locator('.version-catalog-table')).toBeVisible();
        await detail.locator('.version-technical > summary').click();
      }
      for(const width of [1440,900,390]) {
        await page.setViewportSize({width,height:1000});
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),view+' must fit');
      }
      await page.setViewportSize({width:1440,height:1000});
    }
    await go('embedding');
    await selectLearningFixture(page);
    const visible=page.locator('.latest-embedding');
    await expect(visible.locator('.meaning-point').first()).toBeVisible();
    await expect(visible.getByRole('textbox',{name:'뜻이 가까운 단어 찾기'})).toBeVisible();
    await visible.getByRole('button',{name:'토너',exact:true}).first().click();
    await expect(visible.getByRole('textbox',{name:'뜻이 가까운 단어 찾기'})).toHaveValue('토너');
  });
}
module.exports={uxScenarios};
