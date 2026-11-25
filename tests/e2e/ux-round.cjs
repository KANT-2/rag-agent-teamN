const assert=require('node:assert/strict');
const {expect}=require('playwright/test');
async function uxScenarios({page,step,go,api}) {
  await step('ux: smallest manual quick start and automatic name',async()=>{
    await go('rag-work');
    const catalog=await api('get','/rag-work/catalog');
    const smallest=[...catalog.document_info].sort((a,b)=>(a.page_count??Infinity)-(b.page_count??Infinity) || a.bytes-b.bytes)[0];
    await expect(page.locator('.mini-journey').first()).toBeVisible();
    await page.locator('#work-quick-start').click();
    await page.waitForURL(/work=/);
    const work=await api('get','/rag-work/'+new URL(page.url()).searchParams.get('work'));
    assert.deepEqual(work.source_files,[smallest.filename]);
    assert.ok(work.name && !/^[0-9a-f]{12,}$/.test(work.name));
  });
  await step('ux: version cards, date chips and latest embedding on arrival',async()=>{
    for(const view of ['pdf','chunking','embedding','retrieval']) {
      await go(view);
      const root=page.locator('#view-'+view);
      await expect(root.getByRole('searchbox',{name:'버전 검색',exact:true})).toBeVisible();
      assert.equal(await root.locator('input[type="date"]').count(),0);
      const card=root.locator('.version-card').first();
      if(await card.count()) {
        await expect(card.locator('.version-technical')).not.toHaveAttribute('open');
        assert.ok(!/idx_[a-z0-9]+/.test(await card.innerText()),'index IDs belong in technical details');
        await card.locator('.version-technical > summary').click();
        await expect(card.locator('.version-catalog-table')).toBeVisible();
        await card.locator('.version-technical > summary').click();
      }
      for(const width of [1440,900,390]) {
        await page.setViewportSize({width,height:1000});
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),view+' must fit');
      }
      await page.setViewportSize({width:1440,height:1000});
    }
    await go('embedding');
    const latest=page.getByRole('region',{name:'최신 결과 눈으로 보기'});
    // The labelled wrapper is a div; scope directly rather than pretending the map is a dialog.
    const visible=page.locator('.latest-embedding');
    await expect(visible.locator('.meaning-point').first()).toBeVisible();
    await expect(visible.getByRole('textbox',{name:'뜻이 가까운 단어 찾기'})).toBeVisible();
    await visible.getByRole('button',{name:'토너',exact:true}).first().click();
    await expect(visible.getByRole('textbox',{name:'뜻이 가까운 단어 찾기'})).toHaveValue('토너');
  });
}
module.exports={uxScenarios};
