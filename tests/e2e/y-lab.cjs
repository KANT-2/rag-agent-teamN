const assert=require('node:assert/strict');
const {expect}=require('playwright/test');
async function yLabScenarios({page,go,step,api}) {
  await step('Y0: vectors and meaning map are actually visible inside their cards',async()=>{
    await go('embedding');
    const view=page.locator('.latest-embedding .embedding-learning');
    await expect.poll(()=>view.locator('.meaning-point').count()).toBeGreaterThan(0);
    for(const width of [1440,900,390]) {
      await page.setViewportSize({width,height:1000});
      const vector=view.locator('.meaning-selection');
      await vector.scrollIntoViewIfNeeded();
      const bars=vector.locator('.vector-bars > span[data-vector-value]');
      await expect(bars).toHaveCount(12);
      const card=await vector.boundingBox();
      for(const bar of await bars.all()) {
        await expect(bar).toBeVisible();
        const box=await bar.boundingBox(),ink=await bar.locator('i').boundingBox();
        assert.ok(box.height>0 && ink.height>0,'each real numeric bar must have visible height');
        assert.ok(box.x>=card.x && box.x+box.width<=card.x+card.width && box.y>=card.y && box.y+box.height<=card.y+card.height,'vector bars must stay in their card');
      }
      const map=view.locator('.meaning-map');
      await map.scrollIntoViewIfNeeded();
      const geometry=await map.evaluate(node=>{
        const map=node.getBoundingClientRect(),points=[...node.querySelectorAll('.meaning-point')].map(point=>point.getBoundingClientRect());
        const inside=points.filter(point=>point.left>=map.left && point.right<=map.right && point.top>=map.top && point.bottom<=map.bottom).length;
        return {ratio:inside/points.length,blank:Math.min(...points.map(point=>point.top))-map.top};
      });
      assert.ok(geometry.ratio>=.9,`at least 90% of points must fit at ${width}px`);
      assert.ok(geometry.blank<=80,`map has ${geometry.blank}px empty space above points`);
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth),`no horizontal overflow at ${width}px`);
    }
    await page.setViewportSize({width:1440,height:1000});
  });
}
module.exports={yLabScenarios};
