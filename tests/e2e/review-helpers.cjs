const {expect}=require('playwright/test');
async function selectLearningFixture(page) {
  const select=page.locator('#view-embedding .latest-embedding').getByRole('combobox',{name:'눈으로 볼 결과',exact:true});
  await expect(select).toBeEnabled();
  const hash=select.locator('option').filter({hasText:/hash-/}).first();
  if(await hash.count())await select.selectOption(await hash.getAttribute('value'));
  await expect.poll(()=>page.locator('.latest-embedding .meaning-point').count()).toBeGreaterThan(0);
}
async function openVersionDetails(row) {
  await row.waitFor({state:'attached'});
  const view=row.locator('xpath=ancestor::section[starts-with(@id,"view-")][1]');
  const search=view.getByRole('searchbox',{name:'버전 검색',exact:true});
  if(await search.count()) {
    const query=(await search.inputValue()).trim();
    await expect.poll(()=>new URL(row.page().url()).searchParams.get('q') || '').toBe(query);
    await expect(view.locator('.catalog-results')).toHaveAttribute('aria-busy','false');
  }
  const parent=row.locator('xpath=ancestor::details[contains(@class,"version-members")]');
  if(await parent.count() && !(await parent.evaluate(node=>node.open)))await parent.locator(':scope > summary').click();
  // 행을 고르면 오른쪽 상세 패널이 그 결과를 보여 준다
  await row.locator(':scope > .version-row-select').click();
  const detail=view.locator('.catalog-detail');
  await expect(detail).toHaveAttribute('data-record',await row.getAttribute('data-record'));
  return detail;
}
module.exports={selectLearningFixture,openVersionDetails};
