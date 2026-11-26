/* Exercise the real hooks and component without a DOM, browser or TestClient. */
const assert = require('node:assert/strict');
const {buildSync} = require('esbuild');
const React = require('react');
const original = {...React};
let slots, cursor, effects, dirty;
const changed = (a,b) => !a || !b || a.length!==b.length || a.some((value,i)=>!Object.is(value,b[i]));
React.useState = initial => {
  const i=cursor++;
  if(!slots[i]) slots[i]={value:typeof initial==='function'?initial():initial};
  return [slots[i].value, next=>{
    const value=typeof next==='function'?next(slots[i].value):next;
    if(!Object.is(value,slots[i].value)){slots[i].value=value;dirty=true;}
  }];
};
React.useMemo = (create,deps) => {
  const i=cursor++;
  if(!slots[i] || changed(slots[i].deps,deps))slots[i]={value:create(),deps};
  return slots[i].value;
};
React.useCallback = (fn,deps) => React.useMemo(()=>fn,deps);
React.useRef = value => React.useMemo(()=>({current:value}),[]);
React.useEffect = (create,deps) => {
  const i=cursor++;
  if(!slots[i] || changed(slots[i].deps,deps)) {
    const prior=slots[i];slots[i]={deps};
    effects.push(()=>{prior?.cleanup?.();slots[i].cleanup=create();});
  }
};
const result=buildSync({stdin:{contents:'export {EmbeddingLearning} from "./frontend/components/EmbeddingLearning.jsx";',resolveDir:process.cwd()},bundle:true,platform:'node',format:'cjs',jsx:'automatic',write:false,external:['react','react/jsx-runtime','react-dom']});
const moduleObject={exports:{}};
new Function('require','module','exports',result.outputFiles[0].text)(require,moduleObject,moduleObject.exports);
const {EmbeddingLearning}=moduleObject.exports;
const calls=[];
global.fetch=async (url,options)=>{
  calls.push({url,body:JSON.parse(options.body)});
  const value=url.endsWith('/map') ? {points:[{id:'c',pages:[2],text:'토너 카트리지',document:'manual.pdf'}],sampled:1,total:1,head:[.2],dimension:1,neighbours:[]} : {terms:['토너'],count:1,neighbours:[]};
  return new Response(JSON.stringify(value),{headers:{'Content-Type':'application/json'}});
};
async function mounted(props) {
  slots=[];dirty=true;let tree;
  for(let turn=0;turn<30;turn++) {
    if(dirty) {dirty=false;cursor=0;effects=[];tree=EmbeddingLearning(props);effects.forEach(effect=>effect());}
    await new Promise(setImmediate);
    if(!dirty)break;
  }
  for(const slot of slots)slot?.cleanup?.();
  return tree;
}
(async()=>{
  for(const props of [
    {record:{kind:'index',record_id:'index-fixture'}},
    {record:{kind:'version',record_id:'version-fixture'}},
    {result:{attempt_id:'work-fixture',rows:[{index_version:'work-index'}]}},
  ]) {
    calls.length=0;await mounted(props);
    const requests=calls.filter(call=>call.url.endsWith('/map'));
    assert.equal(requests.length,1,'a valid saved vector source must fetch a real map on mount');
    assert.ok(requests[0].body.index_version || requests[0].body.record_id);
    assert.equal(requests[0].body.confirm_cost,false);
    assert.equal(calls.filter(call=>call.url.endsWith('/words')).length,1);
  }
  calls.length=0;await mounted({});assert.equal(calls.length,0,'an unfinished step must not request a map');
  console.log('embedding mount requests: passed');
})().finally(()=>Object.assign(React,original)).catch(error=>{console.error(error);process.exitCode=1;});
