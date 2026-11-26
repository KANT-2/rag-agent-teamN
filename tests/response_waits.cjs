const assert=require('node:assert/strict');
const {guardResponseWaits,responseDuring}=require('./e2e/response-waits.cjs');
(async()=>{
  const unhandled=[];process.on('unhandledRejection',error=>unhandled.push(error));
  const page={waitForResponse:()=>new Promise((_resolve,reject)=>setTimeout(()=>reject(new Error('missing response')),10))};
  guardResponseWaits(page);
  page.waitForResponse(); // Deliberately abandoned when another action fails.
  await assert.rejects(page.waitForResponse(),/missing response/,'awaited responses still must pass');
  await assert.rejects(responseDuring(page,()=>true,async()=>{throw new Error('click failed');}),/click failed/);
  await new Promise(resolve=>setTimeout(resolve,25));
  assert.deepEqual(unhandled,[],'abandoned waits cannot kill the E2E summary');
})();
