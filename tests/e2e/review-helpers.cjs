const {expect}=require('playwright/test');
async function selectLearningFixture(page) {
  const select=page.locator('#view-embedding .latest-embedding').getByRole('combobox',{name:'눈으로 볼 결과',exact:true});
  await expect(select).toBeEnabled();
  const hash=select.locator('option').filter({hasText:/hash-/}).first();
  if(await hash.count())await select.selectOption(await hash.getAttribute('value'));
  await expect.poll(()=>page.locator('.latest-embedding .meaning-point').count()).toBeGreaterThan(0);
}
async function openVersionDetails(row) {
  const parent=row.locator('xpath=ancestor::details[contains(@class,"version-members")]');
  if(await parent.count() && !(await parent.getAttribute('open')))await parent.locator(':scope > summary').click();
  const detail=row.locator(':scope > .version-row-detail');
  if(await detail.count() && !(await detail.getAttribute('open')))await detail.locator(':scope > summary').click();
}
module.exports={selectLearningFixture,openVersionDetails};
