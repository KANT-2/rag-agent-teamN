const assert=require('node:assert/strict');
const {expect}=require('playwright/test');
async function jobsScenarios({page,go,step,api}) {
  await step('jobs: page, filters, badge, failed actions and legacy redirect',async()=>{
    let fixture;
    let records=await api('get','/jobs?include_personal=true&limit=500');
    if(!records.some(job=>job.status==='failed')) {
      const response=await page.request.post('/test-only/transit-fixture');
      assert.ok(response.ok()); fixture=await response.json();
      records=await api('get','/jobs?include_personal=true&limit=500');
    }
    try {
      await go('jobs');
      await expect(page.locator('#view-jobs h1')).toHaveText('작업 큐');
      await expect(page.locator('.job-card')).toHaveCount(Math.min(50,records.length));
      await page.getByRole('group',{name:'상태',exact:true}).getByRole('button',{name:'멈춤',exact:true}).click();
      const failed=records.filter(job=>job.status==='failed');
      assert.ok(failed.length>0,'failed fixture is required');
      await expect(page.locator('.job-card')).toHaveCount(Math.min(50,failed.length));
      for(const card of await page.locator('.job-card').all()) await expect(card.getByRole('link',{name:'다시 실행할 단계 열기'})).toBeVisible();
      await page.locator('.job-card .card-open').first().click();
      await expect(page.locator('.job-detail')).toBeVisible();
      await page.getByRole('group',{name:'상태',exact:true}).getByRole('button',{name:'전체 상태',exact:true}).click();
      await page.getByRole('group',{name:'종류',exact:true}).getByRole('button',{name:'문서 읽기',exact:true}).click();
      await expect(page.locator('.job-card')).toHaveCount(Math.min(50,records.filter(job=>job.station?.key==='pdf').length));
      await page.getByRole('group',{name:'종류',exact:true}).getByRole('button',{name:'모든 종류',exact:true}).click();
      await page.getByRole('group',{name:'작업자',exact:true}).getByRole('button',{name:'내 작업',exact:true}).click();
      await expect(page.getByRole('button',{name:'내 작업',exact:true})).toHaveAttribute('aria-pressed','true');
      await go('home');
      await page.locator('.top-nav a[href="/jobs"]').click();
      await page.waitForURL(/\/jobs/);
      await page.goto('/traces?tab=work');
      await page.waitForURL(/\/jobs/);
      for(const width of [1440,900,390]) {
        await page.setViewportSize({width,height:1000});
        assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'job page must fit');
      }
    } finally {
      if(fixture)await api('post',`/submissions/${fixture.submission_id}/finish`,{portal_evaluation_completed:true});
      await page.setViewportSize({width:1440,height:1000});
    }
  });
}
module.exports={jobsScenarios};
