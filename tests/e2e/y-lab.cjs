const {selectLearningFixture,openVersionDetails}=require('./review-helpers.cjs');
const assert=require('node:assert/strict');
const {expect}=require('playwright/test');
async function yLabScenarios({page,go,step,api,poll}) {
  await step('Y0: vectors and meaning map are actually visible inside their cards',async()=>{
    await go('embedding');await selectLearningFixture(page);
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
        const visible={left:Math.max(0,map.left),right:Math.min(innerWidth,map.right),top:Math.max(0,map.top),bottom:Math.min(innerHeight,map.bottom)};
        for(let ancestor=node.parentElement;ancestor;ancestor=ancestor.parentElement) {
          const style=getComputedStyle(ancestor),box=ancestor.getBoundingClientRect();
          if(/auto|scroll|hidden|clip/.test(style.overflowY)){visible.top=Math.max(visible.top,box.top);visible.bottom=Math.min(visible.bottom,box.bottom);}
          if(/auto|scroll|hidden|clip/.test(style.overflowX)){visible.left=Math.max(visible.left,box.left);visible.right=Math.min(visible.right,box.right);}
        }
        const inside=points.filter(point=>point.left>=visible.left && point.right<=visible.right && point.top>=visible.top && point.bottom<=visible.bottom).length;
        return {ratio:inside/points.length,blank:Math.min(...points.map(point=>point.top))-map.top};
      });
      assert.ok(geometry.ratio>=.9,`at least 90% of points must fit at ${width}px`);
      assert.ok(geometry.blank<=80,`map has ${geometry.blank}px empty space above points`);
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth),`no horizontal overflow at ${width}px`);
    }
    await page.setViewportSize({width:1440,height:1000});
  });
  await step('Y1: compact input selection and sticky live examples fit every dialog',async()=>{
    for(const [screen,title] of [['pdf','문서 읽기'],['chunking','조각 나누기'],['embedding','검색용 변환·색인'],['retrieval','찾아보기']]) {
      await page.setViewportSize({width:1440,height:1000});await go(screen);
      await page.locator(`#view-${screen} .page-head`).getByRole("button",{name:"고급: 이 단계만 따로 만들기"}).click();
      const dialog=page.getByRole('dialog',{name:title,exact:true}),example=dialog.locator('.option-examples'),controls=dialog.locator('.settings-controls');
      await expect(example).toBeVisible();
      // Measure only after the opening animation and first example load have settled.
      const settled=async locator=>{let last=null;for(let i=0;i<40;i++){const box=await locator.boundingBox();if(last && box && Math.abs(box.x-last.x)<.5 && Math.abs(box.y-last.y)<.5 && Math.abs(box.height-last.height)<.5)return box;last=box;await page.waitForTimeout(100);}return last;};
      const right=await settled(example),left=await controls.boundingBox(),body=await dialog.locator('.modal-body').boundingBox();
      assert.ok(right.x>=left.x+left.width && right.y>=body.y && right.y+right.height<=body.y+body.height,'desktop example stays next to controls in the visible modal body');
      await controls.evaluate(node=>{node.scrollTop=180;});
      assert.ok(Math.abs((await example.boundingBox()).y-right.y)<2,'example stays in place while changing settings');
      const selection=dialog.locator('.version-picker-selection');
      if(await selection.count()) {
        await selection.scrollIntoViewIfNeeded();
        await expect(selection).not.toContainText('.jsonl');
        await expect(dialog.locator('.version-picker-popover')).toBeHidden();
        await selection.getByRole('button').click();
        await expect(dialog.locator('.version-picker-popover')).toBeVisible();
        await dialog.locator('.version-picker-options input').first().click();
        await expect(dialog.locator('.version-picker-popover')).toBeHidden();
      }
      if(screen==='embedding') {
        const provider=dialog.getByRole('combobox',{name:'임베딩 공급자',exact:true});
        const original=await provider.inputValue();
        const next=await provider.locator('option').evaluateAll((options,current)=>options.find(option=>option.value && option.value!==current)?.value,original);
        assert.ok(next,'the example must compare two actual providers');
        const changed=page.waitForRequest(request=>request.url().endsWith('/api/learning/examples') && request.method()==='POST' && request.postDataJSON().changed?.op===next);
        await provider.selectOption(next);
        assert.equal((await changed).postDataJSON().current.op,original,'changing the provider must keep the original configuration on the left');
        await expect(example.locator('.example-summary')).toContainText('→');
      }
      for(const width of [900,390]) {
        await page.setViewportSize({width,height:1000});await example.scrollIntoViewIfNeeded();
        // Read both boxes in one frame, before an async example can change scroll anchoring.
        const {box,left}=await dialog.evaluate(node=>({box:node.querySelector('.option-examples').getBoundingClientRect().toJSON(),left:node.querySelector('.settings-controls').getBoundingClientRect().toJSON()}));
        assert.ok(box.y>=left.y+left.height && box.x>=0 && box.x+box.width<=width,`narrow example follows settings and fits the screen: ${JSON.stringify({screen,width,box,left})}`);
      }
      await dialog.getByRole('button',{name:'취소',exact:true}).click();
    }
    await page.setViewportSize({width:1440,height:1000});
  });

  await step('Y3: purpose, lineage and previous result comparison survive saving',async()=>{
    const purpose='Y3 표와 본문이 함께 읽히는지 확인해요';
    const job=await api('post','/data/versions/pdf',{filename:'sample_manual.pdf',parse:{op:'pymupdf',params:{}},purpose});
    await poll(()=>api('get',`/data/versions/jobs/${job.job_id}`),job=>job.status==='done');
    await go('pdf');await page.reload();
    const card=page.locator('#view-pdf .version-cards .version-card').filter({hasText:purpose});
    await expect(card).toBeVisible();
    const detail=await openVersionDetails(card);
    await expect(detail.locator('.version-story-body')).toContainText(purpose);
    await expect(detail.locator('.version-lineage a').first()).toBeVisible();
    await detail.getByRole('button',{name:'이전 결과와 비교',exact:true}).click();
    const comparison=page.getByRole('dialog',{name:'이전 결과와 비교',exact:true});
    await expect(comparison.getByRole('combobox',{name:'비교할 이전 결과'})).toBeVisible();
    await expect(comparison).toContainText('이전 결과 → 지금 결과');
    await comparison.getByRole('button',{name:'닫기',exact:true}).click();
  });

  await step('Y4: repeat keeps the original question set and score chart links to real attempts',async()=>{
    await go('experiments');
    // 비교 실험은 비교 기록 표에서 시작한다. 가장 최근 실험을 연다.
    await page.locator('.comparison-table').getByRole('button',{name:'열기',exact:true}).first().click();
    const chart=page.getByRole('region',{name:'실험실 점수 기록'});
    const progress=page.locator('.experiment-progress');
    await expect(progress).toBeVisible();
    const points=progress.locator('.score-chart a');
    if(await points.count()) {
      const box=await progress.boundingBox(),point=await points.first().boundingBox();
      assert.ok(point.x>=box.x && point.x+point.width<=box.x+box.width,'score points must fit their card');
    }
    await progress.getByRole('button',{name:'하나만 바꿔 다시 실험',exact:true}).click();
    const wizard=page.getByRole('dialog',{name:/^새 실험/});
    await expect(wizard).toBeVisible();
    await wizard.locator('#exp-wizard-next').click();
    await expect(wizard.locator('#exp-wizard-heading')).toContainText('2/3');
    await expect(wizard).toContainText('같은 질문');
    await wizard.getByRole('button',{name:'취소',exact:true}).click();
  });

  await step('Y6: hypothesis, human decision and experiment lineage persist',async()=>{
    await go('experiments');
    // 비교 실험은 비교 기록 표에서 시작한다. 가장 최근 실험을 연다.
    await page.locator('.comparison-table').getByRole('button',{name:'열기',exact:true}).first().click();
    const reflection=page.getByRole('region',{name:'가설과 내 판단',exact:true});
    await expect(reflection).toBeVisible();
    await reflection.getByRole('combobox',{name:'가설에 대한 내 판단',exact:true}).selectOption('inconclusive');
    await reflection.getByRole('combobox',{name:'이 설정은 어떻게 할까요?',exact:true}).selectOption('hold');
    await reflection.getByRole('textbox',{name:'판단 메모',exact:true}).fill('품질과 비용을 더 확인한 뒤 결정해요.');
    const saved=page.waitForResponse(response=>/\/api\/experiments\/[^/]+\/note$/.test(new URL(response.url()).pathname) && response.request().method()==='PUT');
    await reflection.getByRole('button',{name:'내 판단 저장',exact:true}).click();
    assert.ok((await saved).ok());
    await page.reload();
    await expect(page.getByRole('region',{name:'가설과 내 판단'}).getByRole('textbox',{name:'판단 메모',exact:true})).toHaveValue('품질과 비용을 더 확인한 뒤 결정해요.');
    await page.getByRole('button',{name:'실험 계보로 보기',exact:true}).click();
    await expect(page.getByRole('list',{name:'실험 계보',exact:true})).toBeVisible();
    await page.getByRole('button',{name:'실험 목록으로 보기',exact:true}).click();
    await page.locator('#exp-new').click();
    const wizard=page.getByRole('dialog',{name:/^새 실험/});
    await expect(wizard.locator('#exp-new-hypothesis')).toBeVisible();
    await wizard.locator('#exp-new-hypothesis').fill('후보를 늘리면 정답 근거를 더 찾을 거예요.');
    await wizard.getByRole('button',{name:'취소',exact:true}).click();
  });

  await step('Y7: all remaining screens fit three widths and export review screenshots',async()=>{
    const fs=require('node:fs'),path=require('node:path');
    const output=path.resolve('.uitest/y-lab');fs.mkdirSync(output,{recursive:true});
    for(const width of [1440,900,390]) {
      await page.setViewportSize({width,height:1000});
      for(const view of ['pdf','chunking','embedding','retrieval','artifacts','settings','experiments','rag-work','traces']) {
        await go(view);await page.evaluate(()=>document.fonts.ready);
        const root=page.locator('#main-content > div:not([hidden])');
        await expect(root.getByRole('heading',{level:1})).toHaveCount(1);
        const geometry=await root.evaluate(node=>{
          const limit=document.documentElement.clientWidth;
          const boxes=[...node.querySelectorAll('.page-head,.journey-card,.learning-card,.flow-strip,.stage-intro')].filter(item=>item.getClientRects().length && getComputedStyle(item).visibility!=='hidden').map(item=>({name:item.className,left:item.getBoundingClientRect().left,right:item.getBoundingClientRect().right}));
          return {limit,overflow:document.documentElement.scrollWidth>limit,boxes};
        });
        assert.equal(geometry.overflow,false,`${view} must not overflow at ${width}px`);
        assert.ok(geometry.boxes.every(box=>box.left>=0 && box.right<=geometry.limit+1),`${view} cards must fit: ${JSON.stringify(geometry.boxes)}`);
        await page.screenshot({path:path.join(output,`${width}-${view}.png`),fullPage:true});
      }
    }
    await page.setViewportSize({width:1440,height:1000});
  });

}
module.exports={yLabScenarios};
