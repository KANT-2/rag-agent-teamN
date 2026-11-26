const {responseDuring}=require('./response-waits.cjs');
const assert=require('node:assert/strict');
const {expect}=require('playwright/test');
async function learningScenarios({page,step,go,api,poll,config}) {
  let work;
  const prepare=async()=>work || (work=await api('post','/rag-work',{source_files:['sample_manual.pdf'],name:'옵션을 눈으로 비교해요'}));
  await step('examples: chunk size changes actual boundaries after debounce',async()=>{
    await prepare();await go(`rag-work?work=${work.work_id}&stage=chunking`);
    const panel=page.getByRole('complementary',{name:'바꾸면 이렇게 돼요'});
    await expect(panel.locator('.example-side').first()).toContainText('조각');
    const editor=page.locator('#work-editor');
    await editor.getByRole('spinbutton',{name:/앞 조각과 겹칠 길이/}).fill('0');
    const response=page.waitForResponse(response=>response.url().endsWith('/learning/examples') && response.request().postDataJSON()?.changed?.levels?.at(-1)?.steps?.some(item=>item.params?.size===80));
    await editor.getByRole('spinbutton',{name:/조각 하나의 크기/}).fill('80');
    const data=await (await response).json();
    assert.ok(data.changed.count>data.current.count);
    await expect(panel.locator('.example-changed').first()).toBeVisible();
    assert.ok(data.source.page>1);
  });
  await step('examples: table extraction shows actual Markdown table',async()=>{
    const parsedWork=await prepare();assert.ok(parsedWork.work_id,'actual saved work ID is required');
    await go(`rag-work?work=${parsedWork.work_id}&stage=parse`);
    await expect(page.locator('#work-stage-form')).toBeVisible();
    const editor=page.locator('#work-editor');
    while(await editor.locator('details:not([open]) > summary').count()) await editor.locator('details:not([open]) > summary').first().click();
    const panel=page.getByRole('complementary',{name:'바꾸면 이렇게 돼요'});
    const response=await responseDuring(page,response=>response.url().endsWith('/learning/examples') && response.request().postDataJSON()?.changed?.params?.extract_tables===true,
      ()=>editor.getByRole('checkbox',{name:'표 추출',exact:true}).check());
    const data=await response.json();assert.ok(data.changed.tables.length);
    await expect(panel.locator('.example-side').nth(1)).toContainText('|');
  });
  await step('examples: top-k moves the discard line',async()=>{
    work=await api('post','/rag-work',{source_files:['sample_manual.pdf'],name:'후보 수 경계 실제 조각'});
    const parsed=await api('get',`/rag-work/${work.work_id}/steps/parse/config`);
    await api('post',`/rag-work/${work.work_id}/steps/parse/start`,{config:parsed.config,revision:parsed.revision});
    await poll(()=>api('get',`/rag-work/${work.work_id}`),value=>value.job?.stage==='parse' && value.job?.status==='done');
    await go(`rag-work?work=${work.work_id}&stage=chunking`);
    await page.locator('#work-editor').getByRole('spinbutton',{name:/앞 조각과 겹칠 길이/}).fill('0');
    await page.locator('#work-editor').getByRole('spinbutton',{name:/조각 하나의 크기/}).fill('80');
    await page.locator('#work-run').click();
    await poll(()=>api('get',`/rag-work/${work.work_id}`),value=>value.job?.stage==='chunking' && value.job?.status==='done');
    await go(`rag-work?work=${work.work_id}&stage=bm25`);
    const panel=page.getByRole('complementary',{name:'바꾸면 이렇게 돼요'});
    await panel.getByRole('textbox',{name:'예시 질문',exact:true}).fill('Printer');
    const response=page.waitForResponse(response=>response.url().endsWith('/learning/examples') && response.request().postDataJSON()?.changed?.step?.params?.top_k===1);
    await page.locator('#work-editor').getByRole('spinbutton',{name:/먼저 고를 조각 수/}).fill('1');
    const data=await (await response).json();assert.equal(data.changed.cutoff,1);assert.ok(data.changed.rows.length>1,'fixture must include real discarded candidates');
    await expect(panel.locator('.example-side').nth(1)).toContainText('이 아래는 버려져요');
  });
  let index;
  const preparedIndex=async()=>{
    if(index)return index;
    let found=(await api('get','/indexes')).find(item=>item.pipeline?.indexes?.some(ix=>ix.embedder?.op==='hash'));
    if(!found){const queued=await api('post','/indexes',{config,user:'e2e'});await poll(()=>api('get',`/jobs/${queued.job_id}`),job=>job.status==='done');found=(await api('get','/indexes')).find(item=>item.pipeline?.indexes?.some(ix=>ix.embedder?.op==='hash'));}
    assert.ok(found,'hash fixture index must exist');index=found.index_version;return index;
  };
  await step('embedding learning: choose a map point and read its original text',async()=>{
    const version=await preparedIndex();
    const mapResponse=page.waitForResponse(response=>response.url().endsWith('/learning/map') && response.ok() && response.request().postDataJSON()?.index_version===version);
    await go(`embedding?kind=index&version=${version}`);
    const mapped=await (await mapResponse).json();assert.ok(mapped.points.length>0,'map API must return actual points');
    assert.ok(mapped.neighbours.every(row=>row.text && row.label && row.pdf_pages.length),'neighbours include text and pages');
    const root=page.locator('#embedding-result .embedding-learning');
    await expect(root.locator('.meaning-point')).toHaveCount(mapped.points.length);
    await expect(root.locator('.meaning-point').first()).toBeVisible();
    const selected=page.waitForResponse(response=>response.url().endsWith('/learning/map') && response.ok() && response.request().postDataJSON()?.selected===1 && response.request().postDataJSON()?.index_version===version);
    await root.locator('.meaning-point').nth(1).focus();await page.keyboard.press('Enter');
    const chosen=await (await selected).json();
    const original=root.locator('.learning-source-text');
    await expect(original).toContainText(chosen.points[chosen.selected].text);
    await original.scrollIntoViewIfNeeded();await expect(original).toBeVisible();
    await expect(root.locator('.meaning-selection')).toContainText(`PDF ${chosen.points[chosen.selected].pages[0]}쪽`);
    const card=await root.locator('.meaning-selection').boundingBox(),excerpt=await original.boundingBox();
    assert.ok(excerpt.height>0 && excerpt.x>=card.x && excerpt.x+excerpt.width<=card.x+card.width && excerpt.y>=card.y && excerpt.y+excerpt.height<=card.y+card.height,'selected source text fits its visible card');
    const viewport=await page.locator('#embedding-result .modal-body').boundingBox();
    assert.ok(excerpt.y>=viewport.y && excerpt.y+excerpt.height<=viewport.y+viewport.height,'selected source text must be inside the dialog viewport');
    await page.keyboard.press('ArrowRight');
    await expect(root.locator('.meaning-point[aria-pressed="true"]')).toHaveCount(1);
    await page.getByRole('dialog').getByRole('button',{name:'닫기',exact:true}).click();
  });
  await step('embedding learning: work result draws actual map points',async()=>{
    const mapWork=await api('post','/rag-work',{source_files:['sample_manual.pdf'],name:'작업의 실제 뜻 지도'});
    for(const stage of ['parse','chunking','embed']) {
      const detail=await api('get',`/rag-work/${mapWork.work_id}/steps/${stage}/config`);
      const settings=stage==='embed' ? {op:'hash',params:{dim:64}} : detail.config;
      const queued=await api('post',`/rag-work/${mapWork.work_id}/steps/${stage}/start`,{config:settings,revision:detail.revision});
      await poll(()=>api('get',`/rag-work/${mapWork.work_id}`),value=>value.job?.job_id===queued.job_id && value.job?.status==='done');
    }
    const response=page.waitForResponse(response=>response.url().endsWith('/learning/map') && response.ok());
    await go(`rag-work?work=${mapWork.work_id}&stage=embed`);
    const data=await (await response).json();assert.ok(data.sampled>0);
    await expect(page.locator('#work-result .meaning-point')).toHaveCount(data.sampled);
  });
  await step('embedding learning: word input shows clickable neighbouring word chips',async()=>{
    const version=await preparedIndex();await go(`embedding?kind=index&version=${version}`);
    const root=page.locator('#embedding-result .embedding-learning');
    await root.getByRole('textbox',{name:'뜻이 가까운 단어 찾기'}).fill('토너');
    await root.getByRole('button',{name:'가까운 단어 보기',exact:true}).click();
    await expect(root.locator('.word-neighbours button').first()).toBeVisible();
    // Hash embeddings test interaction only; no synonym or semantic-quality assertions.
    await root.locator('.word-neighbours button').first().click();
    await expect(root.getByRole('textbox',{name:'뜻이 가까운 단어 찾기'})).not.toHaveValue('');
    await page.getByRole('dialog').getByRole('button',{name:'닫기',exact:true}).click();
  });
  await step('traces: answer sources verdict first, station cards and separated lists',async()=>{
    const version=await preparedIndex();
    let runs=await api('get','/runs?source=all&limit=100');
    if(!runs.some(item=>item.status==='ok' && item.summary?.validation)){const template=await api('post','/experiments',{name:'학습 화면용 답',dataset:'smoke',config,generate:true,enqueue:true});await poll(()=>api('get',`/experiments/${template.experiment_id || template}`),value=>value.experiment?.status==='done');runs=await api('get','/runs?source=all&limit=100');}
    const run=runs.find(item=>item.status==='ok' && item.summary?.validation);assert.ok(run,'completed fixture run required');
    await go(`traces?trace=${run.trace_id}`);
    await expect(page.locator('.trace-answer-card')).toContainText('모델 답');
    await expect(page.locator('.trace-answer-card')).toContainText('정답 쪽');
    await expect(page.locator('.trace-citation-chips').first()).not.toBeEmpty();
    await page.locator('.trace-node').filter({hasText:'근거 모으기'}).click();
    await expect(page.locator('.trace-readable-output')).toContainText('문서 조각');
    await page.locator('#view-traces').getByRole('link',{name:/작업 큐에서 봐요/}).click();
    await page.waitForURL(/\/jobs/);
    await go('traces');
    await expect(page.locator('#view-traces .list-count')).toContainText('질문 실행');
  });
}
module.exports={learningScenarios};
