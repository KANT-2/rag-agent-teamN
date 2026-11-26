const assert = require('node:assert/strict');
const { expect } = require('playwright/test');

async function workExperimentScenarios({ step, page, go, api, poll, config }) {
  await step('work experiments: select saved work results and follow the work shortcut', async () => {
    let work = await api('post', '/rag-work', { source_files: ['sample_manual.pdf'], name: '실험으로 가져올 작업' });
    const root = `/rag-work/${work.work_id}`;
    const catalog = await api('get', '/rag-work/catalog');
    const configs = Object.fromEntries(catalog.workflow.map(row => [row.key, row.config]));
    configs.chunking = structuredClone(config.chunking);
    configs.chunking.levels[0].steps.find(step => step.op === 'recursive').params = {size:64,overlap:8};
    configs.embed = config.indexes[0].embedder;
    for (const stage of ['parse', 'chunking', 'embed']) {
      work = (await api('post', `${root}/steps/${stage}`, { revision: work.revision, config: configs[stage] })).work;
    }
    const embedded = (await api('get', `${root}/steps/embed`)).result;
    const incomplete = await api('post', '/rag-work', { source_files: ['sample_manual.pdf'], name: '색인 미완료 작업' });
    const retrieval = await api('post', '/stage-settings', { stage: 'retrieval', name: '작업 결과의 검색만 변경', config: { method: 'bm25', top_k: 3 } });
    await go('experiments');
    await page.locator('#exp-new').click();
    let dialog = page.getByRole('dialog', { name: '새 실험', exact: true });
    await dialog.getByLabel('단계별로 만들기 결과 사용', { exact: true }).check();
    await expect(dialog.locator('#exp-wizard-next')).toBeDisabled();
    await dialog.getByRole('searchbox', { name: '단계별 작업 찾기' }).fill('실험으로 가져올 작업');
    await expect(dialog.locator('#exp-new-work option')).toHaveCount(2);
    await dialog.getByLabel('기준 작업', { exact: true }).selectOption(work.work_id);
    await expect(dialog).toContainText('다시 계산하지 않고 사용해요');
    // A selection remains present even when a later search has no matches.
    await dialog.getByRole('searchbox', { name: '단계별 작업 찾기' }).fill('없는 작업 이름');
    await expect(dialog).toContainText('일치하는 작업이 없어요');
    await expect(dialog.locator('#exp-new-work')).toHaveValue(work.work_id);
    await dialog.locator('#exp-new-stage').selectOption('retrieval');
    await dialog.locator('#exp-new-value-search').fill(retrieval.name);
    await dialog.getByRole('option', { name: retrieval.name, exact: true }).click();
    await dialog.locator('#exp-wizard-next').click();
    await dialog.locator('#exp-new-dataset').selectOption('smoke');
    await dialog.locator('#exp-wizard-next').click();
    await expect(dialog.locator('.setting-summary-line')).toContainText('단계별로 만들기 결과');
    await dialog.locator('#exp-new-submit').click();
    await page.waitForURL(url => url.searchParams.has('exp'));
    const bId = new URL(page.url()).searchParams.get('exp');
    const b = (await poll(() => api('get', `/experiments/${bId}`), row => row.experiment.status === 'done')).experiment;
    const a = (await api('get', `/experiments/${b.parent_experiment_id}`)).experiment;
    assert.equal(a.status, 'done');
    assert.equal(a.index_version, b.index_version);
    for (const row of [a, b]) {
      assert.equal(row.notes.base_work, work.work_id);
      assert.deepEqual(row.notes.data, { sources: [{ kind: 'work', record_id: embedded.attempt_id }] });
    }
    assert.equal((await api('get', root)).revision, work.revision);

    // Results load independently of optional analysis, and names can be edited in place.
    await expect(page.locator('.experiment-scorecards')).toBeVisible();
    await expect(page.locator('.experiment-insight')).toHaveCount(0);
    await page.getByRole('button', {name:'실험 이름 변경',exact:true}).click();
    let rename = page.getByRole('dialog', {name:'실험 이름 변경',exact:true});
    await rename.getByRole('textbox', {name:'실험 이름',exact:true}).fill('이름을 바꾼 실험');
    await rename.getByRole('button', {name:'저장',exact:true}).click();
    await expect(page.locator('#exp-detail-title')).toHaveText('이름을 바꾼 실험');
    await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,'experiment-results.png'),fullPage:true});

    await go(`rag-work?work=${work.work_id}&stage=embed`);
    await page.locator('#work-experiment').click();
    dialog = page.getByRole('dialog', { name: '새 실험', exact: true });
    await expect(dialog.getByLabel('단계별로 만들기 결과 사용', { exact: true })).toBeChecked();
    await expect(dialog.getByLabel('기준 작업', { exact: true })).toHaveValue(work.work_id);
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(dialog.getByRole('searchbox', { name: '단계별 작업 찾기' })).toBeVisible();
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth));
      assert.ok(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth + 1));
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await dialog.getByRole('searchbox', { name: '단계별 작업 찾기' }).fill('색인 미완료 작업');
    await expect(dialog.locator('#exp-new-work option')).toHaveCount(3);
    await dialog.getByLabel('기준 작업', { exact: true }).selectOption(incomplete.work_id);
    await expect(dialog).toContainText('색인을 아직 완료하지 않았어요');
    await dialog.getByRole('button', { name: '취소', exact: true }).click();

    // Ask, see completion, and read the answer before the next question form.
    work = await api('put', `${root}/steps/generation/config`, {revision: work.revision, config: config.generation});
    await go(`rag-work?work=${work.work_id}&stage=generation`);
    await page.getByRole('button', {name:'작업 이름 변경',exact:true}).click();
    rename = page.getByRole('dialog', {name:'작업 이름 변경',exact:true});
    await rename.getByRole('textbox', {name:'작업 이름',exact:true}).fill('이름을 바꾼 작업');
    await rename.getByRole('button', {name:'저장',exact:true}).click();
    await expect(page.locator('#work-title')).toHaveText('이름을 바꾼 작업');
    await expect(page.locator('#work-stage-form .option-examples')).toHaveCount(0);
    await page.locator('textarea[name="question"]').fill('용지 걸림을 해결하려면?');
    await page.locator('#work-run').click();
    await poll(() => api('get', root), row => row.job?.status === 'done' && row.completed.includes('generation'));
    await expect(page.getByText('답변 완료', {exact:true})).toBeVisible();
    await expect(page.locator('#work-result .comparison-answer')).toBeVisible();
    await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,'answer-first.png'),fullPage:true});
    assert.ok(await page.locator('#work-result-pane').evaluate(node => Boolean(node.compareDocumentPosition(document.getElementById('work-stage-form')) & Node.DOCUMENT_POSITION_FOLLOWING)));
    await expect(page.locator('#work-generation-settings')).toBeVisible();

    // All thirteen stages keep navigation and settings visible, with a distinct result pane.
    const learningRequests = [];
    const recordLearning = request => { if (/\/api\/learning\/(map|words)/.test(request.url())) learningRequests.push(request.url()); };
    page.on('request', recordLearning);
    for (const stage of catalog.workflow) {
      await go(`rag-work?work=${work.work_id}&stage=${stage.key}`);
      await expect(page.locator('#work-editor')).toBeVisible();
      await expect(page.getByRole('navigation', {name:'작업 단계'}).locator('a')).toHaveCount(13);
      await expect(page.locator('#work-detail details')).toHaveCount(0);
      await expect(page.locator('#work-result-pane')).toBeVisible();
      await expect(page.locator('#work-setting-pane textarea[name="test-question"]')).toHaveCount(0);
      await expect(page.locator('#work-save, #work-preset, #work-pagination')).toHaveCount(0);
      await expect(page.getByRole('button', {name:'용어',exact:true})).toHaveCount(0);
      const settingsBox = await page.locator('#work-setting-pane').boundingBox();
      const resultBox = await page.locator('#work-result-pane').boundingBox();
      assert.ok(settingsBox.x + settingsBox.width <= resultBox.x, `settings and result stay separate: ${stage.key}`);
      assert.ok(Math.abs(settingsBox.y - resultBox.y) < 2, `results start beside settings: ${stage.key}`);
      if (['parse','embed','dense','generation'].includes(stage.key)) {
        await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,`work-stage-${stage.key}.png`),fullPage:true});
      }
    }
    assert.equal(learningRequests.length, 0, 'learning analysis never runs just by opening a stage');
    await go(`rag-work?work=${work.work_id}&stage=embed`);
    const dimensions = page.locator('#work-editor').getByLabel(/^차원/);
    await dimensions.fill(String(config.indexes[0].embedder.params.dim + 64));
    await expect(page.locator('.work-config-state')).toContainText('설정 변경됨');
    await expect(page.locator('.work-result-notice')).toContainText('이전 설정의 결과');
    const before = await api('get', `${root}/steps/embed`);
    assert.equal(before.config.params.dim, config.indexes[0].embedder.params.dim);
    await expect(page.getByRole('heading', {name:'모델에 보낸 텍스트',exact:true})).toBeVisible();
    const vectorList = page.getByRole('list', {name:'벡터 목록',exact:true});
    await expect(vectorList.locator('button')).toHaveCount(8);
    await vectorList.locator('..').evaluate(node => { node.scrollTop = node.scrollHeight; });
    await expect.poll(() => vectorList.locator('button').count()).toBeGreaterThan(8);
    const ninth = vectorList.locator('button').nth(8);
    await ninth.click();
    await expect(ninth).toHaveAttribute('aria-pressed','true');
    await page.getByRole('tab', {name:'벡터 분석',exact:true}).click();
    await expect(page.getByRole('heading', {name:'문서 조각의 뜻 지도',exact:true})).toBeVisible();
    await expect.poll(() => learningRequests.length).toBeGreaterThan(0);
    await expect(page.locator('#work-editor')).toBeVisible();
    await page.getByRole('tab', {name:'실행 결과',exact:true}).click();
    await expect(page.locator('.embedding-learning')).toHaveCount(0);
    await page.getByRole('tab', {name:'실행 정보',exact:true}).click();
    await expect(page.getByRole('heading', {name:'결과를 만든 설정',exact:true})).toBeVisible();
    await expect(page.locator('#work-detail details')).toHaveCount(0);
    page.off('request', recordLearning);
    await go(`rag-work?work=${work.work_id}&stage=dense`);
    await page.locator('#work-editor input[type="number"]').first().fill('3');
    await page.getByRole('tab', {name:'테스트',exact:true}).click();
    await page.locator('#work-result-pane textarea[name="test-question"]').fill('용지 걸림');
    await page.getByRole('button', {name:'테스트 실행',exact:true}).click();
    await expect(page.getByRole('tab', {name:'테스트',exact:true})).toHaveAttribute('aria-selected', 'true');
    await expect(page.locator('#work-result-pane .work-result-rows')).toBeVisible();
    await page.locator('#work-apply').click();
    await expect(page.getByText('설정 완료', {exact:true})).toBeVisible();
    assert.equal(new URL(page.url()).searchParams.get('stage'), 'dense');
    for (const stage of ['parse','embed','generation']) {
      await go(`rag-work?work=${work.work_id}&stage=${stage}`);
      await page.setViewportSize({width:390,height:900});
      await expect(page.locator('#work-editor')).toBeVisible();
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), `mobile width: ${stage}`);
      await expect(page.locator('#work-detail details')).toHaveCount(0);
    }
    await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,'work-stage-mobile.png'),fullPage:true});
    await page.setViewportSize({width:1440,height:1000});

    await page.request.post('/test-only/review-scale');
    await go('traces');
    const answers = page.getByRole('list', {name:'실행 기록 목록',exact:true});
    await expect(answers.locator(':scope > li > button')).toHaveCount(50);
    await answers.evaluate(node => { node.scrollTop = node.scrollHeight; });
    await expect.poll(() => answers.locator(':scope > li > button').count()).toBeGreaterThan(50);
    const identifiers = await answers.locator(':scope > li > button').evaluateAll(nodes => nodes.map(node => node.innerText));
    assert.equal(new Set(identifiers).size, identifiers.length);
    await expect(page.locator('#trace-more')).toHaveCount(0);
    for (const [route, label] of [['home','overview'],['pdf','data'],['rag-work','work-list'],['jobs','queue']]) {
      await go(route);
      await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,`${label}-redesign.png`),fullPage:true});
    }
  });
}

module.exports = { workExperimentScenarios };
