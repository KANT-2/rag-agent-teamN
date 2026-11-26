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
    await dialog.locator('#exp-wizard-next').click();
    await dialog.locator('#exp-new-stage').selectOption('dense');
    await dialog.locator('.experiment-b-editor input[type="number"]').first().fill('3');
    await dialog.locator('#exp-new-dataset').selectOption('smoke');
    await expect(dialog.locator('details')).toHaveCount(0);
    await expect(dialog.locator('.option-examples')).toHaveCount(0);
    await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,'new-experiment-settings.png'),fullPage:true});
    await dialog.locator('#exp-wizard-next').click();
    await expect(dialog.locator('#exp-plan-preview')).toContainText('실험으로 가져올 작업');
    await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,'new-experiment-review.png'),fullPage:true});
    await dialog.locator('#exp-new-submit').click();
    await page.waitForURL(url => url.searchParams.has('exp'));
    const bId = new URL(page.url()).searchParams.get('exp');
    const b = (await poll(() => api('get', `/experiments/${bId}`), row => row.experiment.status === 'done')).experiment;
    const a = (await api('get', `/experiments/${b.parent_experiment_id}`)).experiment;
    assert.equal(a.status, 'done');
    assert.equal(a.index_version, b.index_version);
    const selectedBase = await api('post', '/experiments/plan/base', {base_work:work.work_id});
    assert.equal(a.pipeline_config_hash, selectedBase.config_hash);
    assert.equal(Object.keys(b.changed_fields).length,1);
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
    await expect(page.locator('#view-experiments details')).toHaveCount(0);
    const questionList = page.getByRole('list', {name:'실험 문항 목록',exact:true});
    await expect(questionList.locator(':scope > li > button')).toHaveCount(2);
    await expect(page.locator('.experiment-answer-arm')).toHaveCount(2);
    await expect(page.locator('.experiment-evidence').first()).toBeVisible();
    await questionList.locator('button').nth(1).click();
    await expect(page.locator('.experiment-selected-question > h3')).toHaveText('TS-05 오류 해결');
    const bars = await page.locator('.experiment-metric-arm .track').evaluateAll(nodes => nodes.map(node => {
      const fill = node.querySelector('.fill');
      return {width:node.getBoundingClientRect().width, fill:fill.getBoundingClientRect().width, background:getComputedStyle(fill).backgroundColor};
    }));
    assert.equal(bars.length,2);
    for (const [index,record] of bars.entries()) {
      assert.ok(record.width > 10);
      assert.ok(Math.abs(record.fill - record.width * [a,b][index].summary['hit@5']) < 1.5);
      assert.notEqual(record.background,'rgba(0, 0, 0, 0)');
    }
    await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,'experiment-results.png'),fullPage:true});
    await page.setViewportSize({width:390,height:900});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth));
    await page.screenshot({path:require('node:path').join(process.env.E2E_DIR,'experiment-results-mobile.png'),fullPage:true});
    await page.setViewportSize({width:1440,height:1000});
    await page.getByRole('tab',{name:'전체 설정',exact:true}).click();
    await expect(page.locator('.experiment-settings-readonly > section')).toHaveCount(13);
    await expect(page.locator('#view-experiments .code-box, #view-experiments details')).toHaveCount(0);
    await page.getByRole('tab',{name:'문항별 결과',exact:true}).click();
    const reused = await api('post','/experiments/plan',{dataset:'smoke',base_experiment:a.experiment_id,name:'같은 A로 다시 비교',change:{stage:'dense',config:{step:{op:'dense',params:{top_k:4}}}}});
    assert.equal(reused.reused,a.experiment_id);
    await poll(() => api('get', `/experiments/${reused.experiments[1]}`), value => value.experiment.status === 'done');
    await page.getByRole('button',{name:'실험 목록',exact:true}).click();
    await page.locator('#exp-refresh').click();
    await expect(page.locator('.comparison-table tbody > tr')).toHaveCount(2);

    const paged = await api('post','/experiments/plan',{base_work:work.work_id,dataset:'pagination',name:'문항 스크롤 검증',generate:false});
    const pagedId = paged.experiments[0];
    await poll(() => api('get',`/experiments/${pagedId}?include_results=false`), value => value.experiment.status === 'done');
    await go(`experiments?exp=${pagedId}`);
    const manyQuestions = page.getByRole('list',{name:'실험 문항 목록',exact:true});
    await expect(manyQuestions.locator(':scope > li > button')).toHaveCount(40);
    await manyQuestions.evaluate(node => {node.scrollTop = node.scrollHeight;});
    await expect(manyQuestions.locator(':scope > li > button')).toHaveCount(80);
    await manyQuestions.evaluate(node => {node.scrollTop = node.scrollHeight;});
    await expect(manyQuestions.locator(':scope > li > button')).toHaveCount(105);
    await manyQuestions.locator('button').last().click();
    await expect(page.locator('.experiment-selected-question > h3')).toHaveText('용지 걸림 해결 104');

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

    await go('experiments');
    await page.locator('#exp-new').click();
    dialog = page.getByRole('dialog', {name:'새 실험',exact:true});
    await dialog.getByLabel('기준 설정만 실행',{exact:true}).check();
    await dialog.locator('#exp-wizard-next').click();
    await expect(dialog.locator('#exp-new-stage')).toHaveCount(0);
    await dialog.getByLabel('질문 직접 입력',{exact:true}).check();
    await dialog.locator('#exp-new-questions').fill('용지 걸림을 어떻게 해결하나요?');
    await expect(dialog).toContainText('이 설정은 OpenAI API 키가 필요합니다.');
    await expect(dialog.locator('#exp-wizard-next')).toBeDisabled();
    await dialog.getByLabel('OpenAI API 키',{exact:true}).fill('sk-e2e-experiment-test');
    await dialog.getByRole('button',{name:'키 저장',exact:true}).click();
    await dialog.locator('#exp-wizard-next').click();
    await dialog.locator('#exp-new-name').fill('직접 질문 답변 확인');
    await dialog.locator('#exp-new-submit').click();
    await page.waitForURL(url => url.searchParams.has('exp'));
    const singleId = new URL(page.url()).searchParams.get('exp');
    const single = (await poll(() => api('get',`/experiments/${singleId}`), value => value.experiment.status === 'done')).experiment;
    assert.equal(single.notes.generate,true);
    assert.ok(!single.notes.comparison);
    await expect(page.locator('#view-experiments .comparison-answer')).toBeVisible();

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
