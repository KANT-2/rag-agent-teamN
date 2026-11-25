const assert = require('node:assert/strict');
const { buildSync } = require('esbuild');
const bundle = buildSync({entryPoints:['frontend/screens/workbench/default-run.js'],bundle:true,platform:'node',format:'cjs',write:false});
const loaded={exports:{}}; new Function('module','exports','require',bundle.outputFiles[0].text)(loaded,loaded.exports,require);
const {runDefaults}=loaded.exports;
const workflow=['parse','chunking','embed','query','query_embedding','dense','bm25','fusion','rerank','context','prompt','generation','validation'].map(key=>({key,config:{key}}));
const timer=global.setTimeout;
global.setTimeout=(fn,ms,...args)=>timer(fn,ms === 1200 ? 0 : ms,...args);
async function scenario(failAt, completed=[]) {
  let work={revision:0,completed:[...completed],job:null};
  let requests=[], updates=[], stages=[];
  global.fetch=async (url,options) => {
    const body=options.body && JSON.parse(options.body);
    if (options.method === 'POST') {
      const key=url.split('/').at(-2); requests.push(['run',key]);
      assert.equal(body.revision,work.revision,'each start uses the latest revision');
      if (key === 'generation') assert.equal(body.question,'질문');
      work.job={job_id:key,stage:key,status:'running'};
      return Response.json(work.job);
    }
    if (options.method === 'PUT') {
      const key=url.split('/').at(-2); requests.push(['config',key]);
      assert.equal(body.revision,work.revision); work.revision++;
      return Response.json(work);
    }
    if (work.job?.status === 'running') {
      if (failAt === work.job.stage) work.job={...work.job,status:'failed',error:'fixture failure'};
      else {
        work.completed.push(...(work.job.stage === 'generation' ? workflow.slice(3).map(s=>s.key) : [work.job.stage]));
        work.job={...work.job,status:'done'}; work.revision++;
      }
    }
    return Response.json(work);
  };
  const run=()=>runDefaults({workId:'w',workflow,question:'질문',signal:new AbortController().signal,onWork:value=>updates.push(value),onStage:value=>stages.push(value)});
  return {run,requests,updates,stages};
}
(async()=>{
  const success=await scenario(null);
  const work=await success.run();
  assert.ok(work.completed.includes('validation'));
  assert.deepEqual(success.requests.filter(r=>r[0]==='run').map(r=>r[1]),['parse','chunking','embed','generation']);
  assert.equal(success.requests.filter(r=>r[0]==='config').length,9);
  assert.ok(success.requests.findIndex(r=>r[0]==='config' && r[1]==='validation') < success.requests.findIndex(r=>r[0]==='run' && r[1]==='generation'),'validation defaults must be saved before generation consumes them');
  const failed=await scenario('chunking');
  await assert.rejects(failed.run,error=>error.stage==='chunking' && error.message.includes('조각 나누기역'));
  assert.deepEqual(failed.requests.filter(r=>r[0]==='run').map(r=>r[1]),['parse','chunking']);
  const resume=await scenario(null,['parse','chunking']);
  await resume.run();
  assert.deepEqual(resume.requests.filter(r=>r[0]==='run').map(r=>r[1]),['embed','generation']);
  const aborted=new AbortController(); aborted.abort();
  await assert.rejects(()=>runDefaults({workId:'w',workflow,question:'질문',signal:aborted.signal,onWork:()=>{},onStage:()=>{}}),error=>error.name==='AbortError');
  console.log('default-run: success, stop-on-error, resume, revision and abort passed');
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>{global.setTimeout=timer;});
