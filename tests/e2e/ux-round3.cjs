const assert=require('node:assert/strict');
const {expect}=require('playwright/test');

async function uxRound3Scenarios({page,step,api}) {
  await step('ux3 X1.2: delayed map and word results replace fixed learning regions',async()=>{
    const versions=await api('get','/data/versions/embedding?status=done&free_only=true&limit=100');
    const record=versions.records.find(record=>record.provider==='hash');
    assert.ok(record,'a completed hash fixture is required, without external model calls');
    const probe=await page.context().newPage();
    let mapRelease,wordRelease,mapReceived,wordReceived;
    const mapGate=new Promise(resolve=>{mapRelease=resolve;}),wordGate=new Promise(resolve=>{wordRelease=resolve;});
    const mapPending=new Promise(resolve=>{mapReceived=resolve;}),wordPending=new Promise(resolve=>{wordReceived=resolve;});
    await probe.route('**/api/data/versions/embedding*',route=>{
      const url=new URL(route.request().url());
      return url.searchParams.get('free_only')==='true'?route.fulfill({json:{...versions,records:[record],total:1}}):route.continue();
    });
    await probe.route('**/api/learning/map',async route=>{const response=await route.fetch();mapReceived();await mapGate;await route.fulfill({response});});
    await probe.route('**/api/learning/words',async route=>{const response=await route.fetch();wordReceived();await wordGate;await route.fulfill({response});});
    try {
      await probe.goto('/embedding');
      await expect(probe.getByRole('combobox',{name:'눈으로 볼 결과',exact:true})).toBeEnabled();
      await probe.getByRole('combobox',{name:'눈으로 볼 결과',exact:true}).selectOption(`${record.kind}:${record.record_id}`);
      await Promise.all([mapPending,wordPending]);
      await probe.evaluate(()=>document.fonts.ready);
      const learning=probe.locator('.latest-embedding .embedding-learning');
      await expect(learning.locator('.learning-word-count')).toContainText('단어를 고르는 중이에요');
      await expect(learning).not.toContainText('실제 문서에서 0개를 골랐어요');
      const regions=['.learning-scroll','.learning-word-results','.learning-map-feedback','.meaning-map','.meaning-selection','.learning-neighbours','.learning-difference'];
      const boxes=()=>learning.evaluate((node,regions)=>regions.map(selector=>{const r=node.querySelector(selector).getBoundingClientRect();return {y:r.y,height:r.height};}),regions);
      const before=await boxes();
      const feedback=await learning.locator('.learning-map-feedback').boundingBox(),heading=await probe.locator('#view-embedding .page-head').boundingBox();
      assert.ok(feedback.y>=heading.y+heading.height,'loading feedback cannot cover header actions');
      await probe.evaluate(()=>{
        window.learningShifts=[];
        window.learningObserver=new PerformanceObserver(list=>window.learningShifts.push(...list.getEntries().map(item=>item.value)));
        window.learningObserver.observe({type:'layout-shift',buffered:false});
      });
      mapRelease();
      await expect.poll(()=>learning.locator('.meaning-point').count()).toBeGreaterThan(0);
      assert.deepEqual(await boxes(),before,'map, hash notice and selected chunk must retain all region positions');
      wordRelease();
      await expect(learning.locator('.learning-word-count')).toContainText('실제 문서에서');
      assert.deepEqual(await boxes(),before,'word results must retain all region positions');
      await probe.waitForTimeout(100);
      const shift=await probe.evaluate(()=>window.learningShifts.reduce((sum,value)=>sum+value,0));
      assert.ok(shift<0.001,`delayed learning results shifted by ${shift}`);
    } finally {mapRelease();wordRelease();await probe.close();}
  });
}
module.exports={uxRound3Scenarios};
