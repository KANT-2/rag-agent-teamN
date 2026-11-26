const assert=require('node:assert/strict');
const {expect}=require('playwright/test');
const {selectLearningFixture,openVersionDetails}=require('./review-helpers.cjs');
async function reviewScenarios({page,step,go,api}) {
  let seeded;
  await step('review: operational scale grouped repository and subsecond trace list',async()=>{
    const response=await page.request.post('/test-only/review-scale');assert.ok(response.ok(),await response.text());seeded=await response.json();
    for(const search of ['', '규모 질문']) {
      const start=performance.now(),data=await api('get','/learning/trace-list?limit=50&search='+encodeURIComponent(search));
      const elapsed=performance.now()-start;
      assert.ok(elapsed<1000,`50/${data.total} trace list took ${elapsed.toFixed(1)}ms; target is <1000ms`);
      assert.ok(data.total>=320 && data.records.length===50);
      const seededRows=data.records.filter(row=>(row.question || '').includes('규모 질문'));
      assert.ok(seededRows.length>0 && seededRows.every(row=>(row.answer_preview || '').includes('토너')),'the fast list retains answers');
    }
    await go('pdf');await page.reload();
    const grouped=await api('get','/data/versions/pdf?grouped=true&limit=100');
    assert.ok(grouped.record_total>=140 && grouped.total<=grouped.record_total/2);
    const root=page.locator('#view-pdf');await expect(root.locator('.version-group')).toHaveCount(Math.min(8,grouped.total));
    // 같은 입력의 다른 결과는 목록이 아니라 고른 결과의 상세에 보인다
    const detail=await openVersionDetails(root.locator('.version-card[data-members]').first());
    await expect(detail.locator('.version-members .version-card').first()).toBeVisible();
    assert.ok(await root.evaluate(node=>node.getBoundingClientRect().height)<2350,'70+ read results must fit in less than half the former 4700px page');
  });
  await step('review: IME waits, 300ms debounce, document and nickname search, URL replay',async()=>{
    await go('rag-work');
    const input=page.locator('#work-search'), requests=[];
    const listener=request=>{const url=new URL(request.url());if(url.pathname==='/api/rag-work' && request.method()==='GET')requests.push(url.searchParams.get('search') || '');};
    await expect(input).toBeVisible();await page.waitForTimeout(500);page.on('request',listener);
    try {
      await input.dispatchEvent('compositionstart',{data:''});
      await input.fill('ㄱ');await page.waitForTimeout(400);
      await input.fill('규모');await page.waitForTimeout(400);
      assert.deepEqual(requests,[],'no request may contain unfinished Korean composition');
      await input.dispatchEvent('compositionend',{data:'규모'});
      await expect.poll(()=>requests.length).toBe(1);assert.equal(requests[0],'규모');
      requests.length=0;
      await input.fill('  sec');await input.fill('  second_manual.pdf  ');
      await page.waitForTimeout(150);assert.deepEqual(requests,[],'typing must wait for the debounce');
      await expect.poll(()=>requests.length).toBe(1);assert.equal(requests[0],'second_manual.pdf');
      await expect(page.locator(`#work-list a[href*="${seeded.own_work}"]`)).toBeVisible();
      assert.equal(new URL(page.url()).searchParams.get('q'),'second_manual.pdf');
      await page.reload();await expect(input).toHaveValue('second_manual.pdf');
      await input.fill('운영규모 작성자');await expect(page.locator(`#work-list a[href*="${seeded.own_work}"]`)).toBeVisible();
      await expect.poll(()=>new URL(page.url()).searchParams.get('q')).toBe('운영규모 작성자');
    } finally {page.off('request',listener);}
    await go('pdf');
    const search=page.locator('#view-pdf').getByRole('searchbox',{name:'버전 검색',exact:true});
    await search.fill('  규모 문서 작성자  ');
    await expect.poll(()=>new URL(page.url()).searchParams.get('q')).toBe('규모 문서 작성자');
    await expect(page.locator('#view-pdf .compact-version').first()).toContainText('규모 문서 작성자');
    await page.reload();await expect(search).toHaveValue('규모 문서 작성자');
    await go('settings');await page.goBack();await expect(search).toHaveValue('규모 문서 작성자');
    await search.fill('없는 검색어 999999');await expect(page.locator('#view-pdf .empty-journey')).toContainText('검색 결과가 없어요');
    await expect(page.locator('#view-pdf .flow-strip')).toHaveCount(0);
    await page.locator('#view-pdf .empty-journey').getByRole('button',{name:'검색어 지우기',exact:true}).click();
    await expect.poll(()=>new URL(page.url()).searchParams.has('q')).toBe(false);
  });
  await step('review: artifact question search, empty result recovery and URL',async()=>{
    await go('artifacts');
    await page.locator('#category').selectOption('runs');
    const input=page.locator('#artifact-search');await input.fill('규모 질문');
    await expect(page.locator('.file-list[aria-label="산출물"] button').first()).toContainText('규모 질문');
    await expect.poll(()=>new URL(page.url()).searchParams.get('q')).toBe('규모 질문');
    await page.reload();await expect(input).toHaveValue('규모 질문');
    await input.fill('없을 결과 1234567');
    await expect(page.locator('#view-artifacts .empty-search')).toContainText('검색 결과가 없어요');
    await expect(page.locator('#view-artifacts').getByRole('link',{name:'첫 결과 만들기',exact:true})).toHaveCount(0);
    await page.locator('.empty-search').getByRole('button',{name:'검색어 지우기',exact:true}).click();
    await expect(page.locator('.file-list[aria-label="산출물"] button').first()).toBeVisible();
  });
  await step('review: English glossary search and Korean empty-question feedback',async()=>{
    await page.locator('.top-account').getByRole('button',{name:'용어',exact:true}).click();
    const panel=page.getByRole('dialog',{name:'용어 사전',exact:true}),input=panel.getByRole('searchbox',{name:'용어 찾기',exact:true});
    for(const [term,count,label] of [['top-k',1,'먼저 고를 조각 수'],['chunking',1,'조각 나누기'],['embedding',3,'검색용 변환']]) {
      await input.fill(term);await expect(panel.locator('dt')).toHaveCount(count);await expect(panel.locator('dl')).toContainText(label);
    }
    await panel.getByRole('button',{name:'닫기',exact:true}).click();
    await go('home');
    await expect(page.locator('#view-home').getByRole('button',{name:'질문하기',exact:true})).toBeEnabled();
    await page.locator('#home-question').fill('');await page.locator('#view-home').getByRole('button',{name:'질문하기',exact:true}).click();
    await expect(page.locator('#view-home')).toContainText('물어볼 내용을 적어 주세요');
  });
  await step('review: own failure acknowledgement and bounded shared work detail',async()=>{
    await go('jobs');await page.reload();
    const summary=await api('get','/jobs/summary');assert.ok(summary.my_unacknowledged_failed>0);
    const jobs=await api('get','/jobs?include_personal=true&limit=500'),index=jobs.filter(job=>!job.acknowledged).findIndex(job=>job.job_id===seeded.failed_job);
    assert.ok(index>=0 && index<50);
    const card=page.locator('.job-card').nth(index);await card.getByRole('button',{name:'확인했어요',exact:true}).click();
    await expect.poll(async()=>(await api('get','/jobs/summary')).my_unacknowledged_failed).toBe(summary.my_unacknowledged_failed-1);
    await go(`rag-work?work=${seeded.work_id}&stage=generation`);
    await expect(page.locator('#work-shared')).toBeVisible();
    await expect(page.locator('.work-map')).not.toContainText('지금 실행할 수 있어요');
    for(const width of [1440,900,390]) {
      await page.setViewportSize({width,height:1000});
      const fit=await page.locator('#view-rag-work').evaluate(node=>{const r=node.getBoundingClientRect();return {left:r.left,right:r.right,width:innerWidth,scroll:document.documentElement.scrollWidth};});
      assert.ok(fit.left>=0 && fit.right<=fit.width+1 && fit.scroll<=fit.width,`shared work detail overflows at ${width}`);
      for(const stop of await page.locator('.work-map .work-steps a').all()) {const box=await stop.boundingBox();assert.ok(box.width>0 && box.x>=0 && box.x+box.width<=width+1,'every station stays inside the page');}
    }
    await page.setViewportSize({width:1440,height:1000});
  });
  await step('review: embedding words and map questions submit with Enter',async()=>{
    await go('embedding');await selectLearningFixture(page);
    const root=page.locator('.latest-embedding .embedding-learning');
    const word=root.getByRole('textbox',{name:'뜻이 가까운 단어 찾기',exact:true});
    await word.fill('토너');const words=page.waitForResponse(r=>r.url().endsWith('/learning/words') && r.request().postDataJSON().query==='토너');await word.press('Enter');assert.ok((await words).ok());
    await expect(root.locator('.word-neighbours button').first()).toBeVisible();
    const question=root.getByRole('textbox',{name:'지도에 놓을 예시 질문',exact:true});
    await question.fill('토너 교체');const map=page.waitForResponse(r=>r.url().endsWith('/learning/map') && r.request().postDataJSON().query==='토너 교체');await question.press('Enter');assert.ok((await map).ok());
    await expect(root.locator('.meaning-query')).toBeVisible();
  });
}
module.exports={reviewScenarios};
