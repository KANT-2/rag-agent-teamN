const assert=require('node:assert/strict');
const {buildSync}=require('esbuild');
const output=buildSync({stdin:{contents:`
  import {createElement as h} from 'react';
  import {renderToStaticMarkup} from 'react-dom/server';
  import {TraceGraph} from './frontend/screens/traces/TraceGraph.jsx';
  import {TraceChunkCards} from './frontend/screens/traces/TraceSummary.jsx';
  const rows=[
    ['r','rag_pipeline',null],['q','query_processing','r'],['d','dense_retrieval','r'],
    ['e','query_embedding','d'],['b','bm25_retrieval','r'],['c','context_assembly','r'],
  ].map(([stage_id,stage_name,parent_stage_id],i)=>({stage_id,stage_name,parent_stage_id,start_time:new Date(1000+i*10).toISOString(),duration_ms:i?100:1000,status:'ok'}));
  export const html=renderToStaticMarkup(h(TraceGraph,{stages:rows,selected:1,onSelect:()=>{}}));
  export const rootHtml=renderToStaticMarkup(h(TraceChunkCards,{station:{kind:'rag_pipeline'}}));
`,resolveDir:process.cwd()},bundle:true,platform:'node',format:'cjs',jsx:'automatic',write:false});
const mod={exports:{}};
new Function('require','module','exports',output.outputFiles[0].text)(require,mod,mod.exports);
const {html,rootHtml}=mod.exports;
assert.equal((html.match(/class="trace-route-group(?: trace-parallel)? ?"/g)||[]).length,4);
assert.ok(html.indexOf('data-code="query_embedding"')<html.indexOf('data-code="dense_retrieval"'),'nested vector calculation precedes the search that uses it');
assert.match(html,/class="trace-route-group trace-parallel"><span class="sr-only">두 방법으로 동시에 찾아요<\/span>/,'dense and BM25 are parallel stations');
assert.doesNotMatch(html,/출력을 확인해요|출력 글을 확인해요|옆으로 움직여|숫자 순서대로|줄마다 왼쪽/);
assert.match(html,/class="trace-node-bar"[^>]*><i style="left:[\d.]+%;width:[\d.]+%"/,'each station bar shows when it started and how long it took');
assert.match(html,/trace-time-note/,'the time scale is explained once above the stations');
assert.equal(rootHtml,'','the pipeline container is not shown as an internal output card');
console.log('trace route presentation: passed');
