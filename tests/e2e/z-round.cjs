const {selectLearningFixture,openVersionDetails}=require('./review-helpers.cjs');
const assert=require('node:assert/strict');
const {expect}=require('playwright/test');
async function fits(locator,parent,label) {
  await locator.scrollIntoViewIfNeeded();await expect(locator).toBeVisible();
  const box=await locator.boundingBox(),frame=await parent.boundingBox();
  assert.ok(box.width>0 && box.height>0 && box.x>=frame.x-1 && box.x+box.width<=frame.x+frame.width+1 && box.y>=frame.y-1 && box.y+box.height<=frame.y+frame.height+1,label);
}
async function reachable(locator) {
  await locator.scrollIntoViewIfNeeded();
  assert.ok(await locator.evaluate(node=>{const r=node.getBoundingClientRect(),top=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return top===node || node.contains(top);}), 'the control must receive pointer input');
  await locator.click({trial:true});
}
async function zScenarios({page,go,step,api,poll}) {
  await step('Z1 Z2: source choices cannot cover settings and default chunks have real examples',async()=>{
    await page.setViewportSize({width:1440,height:1000});await go('chunking');
    await page.locator('#view-chunking .page-head').getByRole('button',{name:'고급: 이 단계만 따로 만들기'}).click();
    const dialog=page.getByRole('dialog',{name:'조각 나누기',exact:true}),panel=dialog.locator('.option-examples');
    await expect(dialog.locator('#chunk-setup-preset')).toHaveValue('team-default');
    await expect(panel.locator('.example-summary')).toContainText('아직 바꾼 설정이 없어요');
    await expect(panel.locator('.example-side').first().locator('.example-rows li').first()).toBeVisible();
    await expect(panel.locator('.example-summary')).not.toContainText('0개 → 0개');
    await expect(panel.locator('.example-summary')).not.toContainText('여러 옵션');
    await dialog.locator('.version-picker-selection > button').click();
    // Checking an already selected source may leave the choices open. It must still be possible to use the next control.
    await dialog.locator('.version-picker-options input').first().check();
    const direct=dialog.getByRole('radio',{name:'직접 설정',exact:true});await reachable(direct);await direct.check();
    await expect(direct).toBeChecked();
    const before=await panel.boundingBox();
    await dialog.locator('.settings-controls').evaluate(node=>{node.scrollTop=node.scrollHeight;});
    const after=await panel.boundingBox();assert.ok(Math.abs(before.y-after.y)<2,'the example remains in place when the settings column scrolls');
    await fits(panel,dialog.locator('.modal-body'),'the entire example stays in the visible modal body');
    await dialog.getByRole('button',{name:'취소',exact:true}).click();
  });
  await step('Z2: trace answer actions share one reachable row',async()=>{
    const record=(await api('get','/runs?source=all&limit=100')).find(row=>row.status==='ok' && row.trace_id);
    assert.ok(record,'a real question run is required');await go(`traces?trace=${record.trace_id}`);
    const card=page.locator('.trace-answer-card'),actions=card.locator('.trace-summary-actions');
    for(const name of ['하나만 바꿔 다시 실험','이 설정으로 단계별 작업 열기','이 질문 다시 실행']) {
      const button=actions.getByRole('button',{name,exact:true});await reachable(button);await fits(button,card,`${name} stays inside the answer card`);
    }
    await expect(actions.getByRole('button',{name:'하나만 바꿔 다시 실험',exact:true})).toHaveClass(/btn-primary/);
  });
  await step('Z3: remote settings, authenticated connection, upload and zero-new-item prevention',async()=>{
    await go('settings');
    const personal=page.locator('#personal-api-key'),existing=await api('get','/api-key');
    const issuedResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/api-key' && r.request().method()==='POST');
    const issue=personal.getByRole('button',{name:existing.exists?'개인 키 다시 발급':'개인 키 발급',exact:true});
    await expect(issue).toBeEnabled();await reachable(issue);await issue.click();
    if(existing.exists)await page.getByRole('dialog',{name:'개인 키 다시 발급',exact:true}).getByRole('button',{name:'새 키 발급',exact:true}).click();
    const issued=await issuedResponse;assert.ok(issued.ok());const credential=(await issued.json()).key;
    await personal.getByRole('button',{name:'개인 키 복사',exact:true}).click();
    assert.ok(await page.evaluate(()=>navigator.clipboard.readText())===credential,'the copied personal key must match the issued key');
    const origin=new URL(page.url()).origin,settings=page.getByRole('region',{name:'원격 실험실',exact:true});
    await settings.getByRole('textbox',{name:'원격 주소',exact:true}).fill(origin);
    await settings.getByRole('textbox',{name:'장비 이름',exact:true}).fill('Z 테스트 장비');
    await settings.getByLabel('원격 개인 API 키',{exact:true}).fill(credential);
    await expect(settings.getByRole('link',{name:'원격 실험실에서 개인 키 발급하기',exact:true})).toHaveAttribute('href',origin+'/settings#personal-api-key');
    const saved=page.waitForResponse(r=>r.url().endsWith('/api/remote-sync/settings') && r.request().method()==='PUT');
    await settings.getByRole('button',{name:'연결 저장',exact:true}).click();assert.ok((await saved).ok());
    const checked=page.waitForResponse(r=>r.url().endsWith('/api/remote-sync/connection-test') && r.request().method()==='POST');
    await expect(settings.getByRole('button',{name:'연결 확인',exact:true})).toBeEnabled();await settings.getByRole('button',{name:'연결 확인',exact:true}).click();
    const confirmation=await checked;assert.ok(confirmation.ok());const identity=await confirmation.json();
    assert.ok(identity.nickname && identity.expires_at && !JSON.stringify(identity).includes(credential));
    await expect(settings.locator('.remote-connection-state')).toContainText(`연결됐어요 · 키 주인 ${identity.nickname}`);
    for(const width of [1440,900,390]) {
      await page.setViewportSize({width,height:1000});await fits(settings.getByRole('button',{name:'연결 확인',exact:true}),settings,'connection button stays inside its card');
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth));
    }
    await page.setViewportSize({width:1440,height:1000});
    const queued=await api('post','/data/versions/pdf',{filename:'sample_manual.pdf',parse:{op:'pymupdf',params:{}},alias:'Z 원격 반영 원본'});
    const finished=await poll(()=>api('get',`/data/versions/jobs/${queued.job_id}`),job=>job.status==='done');
    await go('pdf');await page.reload();
    const source=page.locator(`.version-cards .version-card[data-record="${finished.result.record_id}"]`);
    const sourceDetail=await openVersionDetails(source);
    await expect(sourceDetail.locator('.version-facts.version-technical')).toBeVisible();
    await expect(sourceDetail.locator('details')).toHaveCount(0);
    const preflight=page.waitForResponse(r=>r.url().endsWith('/api/remote-sync/check') && r.request().method()==='POST');
    const send=sourceDetail.getByRole('button',{name:'원격에 올리기',exact:true});await reachable(send);await fits(send,sourceDetail,'upload is outside technical details and inside the detail panel');await send.click();
    const plan=await preflight;assert.ok(plan.ok());const first=await plan.json();assert.ok(first.ok && first.create.length>0);
    let upload=page.getByRole('dialog',{name:'원격에 올리기',exact:true});
    await reachable(upload.getByRole('button',{name:'확인하고 올리기',exact:true}));
    const pushed=page.waitForResponse(r=>/^\/api\/remote-sync\/pushes\/[^/]+$/.test(new URL(r.url()).pathname) && r.request().method()==='POST');
    await upload.getByRole('button',{name:'확인하고 올리기',exact:true}).click();assert.ok((await pushed).ok());
    const complete=await poll(()=>api('get',`/remote-sync/pushes/${first.push_id}`),state=>state.status==='done');
    const imported=complete.items.find(item=>item.kind==='parsing');assert.ok(imported?.target_id);
    await expect(upload.getByRole('link',{name:'원격 결과 열기',exact:true})).toBeVisible();await upload.getByRole('button',{name:'닫기',exact:true}).click();
    await go('pdf');await page.reload();
    const importedCard=page.locator(`.version-cards .version-card[data-record="${imported.target_id}"]`);
    await expect(importedCard).toContainText('로컬에서 가져옴');
    const importedDetail=await openVersionDetails(importedCard),badge=importedDetail.getByRole('note',{name:'가져온 결과의 출처',exact:true});
    await expect(importedDetail.locator('.version-facts.version-technical')).toBeVisible();
    await expect(importedDetail.locator('details')).toHaveCount(0);await expect(badge).toContainText('로컬에서 가져옴 · 장비 Z 테스트 장비 · 올린 사람');
    for(const width of [1440,900,390]) {await page.setViewportSize({width,height:1000});await fits(badge,importedDetail,'import provenance is visible in the detail panel');}
    const secondCheck=page.waitForResponse(r=>r.url().endsWith('/api/remote-sync/check') && r.request().method()==='POST');
    await page.setViewportSize({width:1440,height:1000});
    // 가져온 결과가 묶음 대표가 되면 원본은 오른쪽의 같은 입력 결과에서 고른다.
    const original=importedDetail.locator(`.version-members .version-card[data-record="${finished.result.record_id}"]`);
    await (await openVersionDetails(original)).getByRole('button',{name:'원격에 올리기',exact:true}).click();const second=await (await secondCheck).json();assert.ok(second.ok && second.create.length===0 && second.skip.length>0);
    upload=page.getByRole('dialog',{name:'원격에 올리기',exact:true});await expect(upload).toContainText('이미 원격에 모두 있어요');
    await expect(upload.getByRole('button',{name:'확인하고 올리기',exact:true})).toBeDisabled();
    const link=upload.getByRole('link',{name:'원격에서 보기',exact:true});await expect(link).toHaveAttribute('href',second.result_link);await reachable(link);await fits(link,upload,'existing remote result link is reachable inside the dialog');
    await upload.getByRole('button',{name:'닫기',exact:true}).click();await page.setViewportSize({width:1440,height:1000});
  });
}
module.exports={zScenarios};
