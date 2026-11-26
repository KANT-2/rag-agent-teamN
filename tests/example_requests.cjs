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
const timers=new Map();let timerId=0;
global.setTimeout=callback=>{timers.set(++timerId,callback);return timerId;};
global.clearTimeout=id=>timers.delete(id);
const result=buildSync({stdin:{contents:'export {OptionExamples} from "./frontend/components/OptionExamples.jsx";',resolveDir:process.cwd()},bundle:true,platform:'node',format:'cjs',jsx:'automatic',write:false,external:['react','react/jsx-runtime','react-dom']});
const moduleObject={exports:{}};
new Function('require','module','exports',result.outputFiles[0].text)(require,moduleObject,moduleObject.exports);
const calls=[];
global.fetch=async (url,options)=>{
  calls.push(JSON.parse(options.body));
  return new Response(JSON.stringify({summary:'local preview',current:{},changed:{}}),{headers:{'Content-Type':'application/json'}});
};
slots=[];
async function render(props) {
  dirty=true;
  for(let turn=0;turn<30;turn++) {
    if(dirty) {dirty=false;cursor=0;effects=[];moduleObject.exports.OptionExamples(props);effects.forEach(effect=>effect());}
    const pending=[...timers.values()];timers.clear();pending.forEach(callback=>callback());
    await new Promise(setImmediate);
    if(!dirty && !timers.size)return;
  }
  assert.fail('example rendering must settle');
}
(async()=>{
  const local={op:'pymupdf'},external={op:'manual'},props={stage:'parse',workId:'fixture'};
  await render({...props,current:local,changed:external});
  assert.equal(calls.length,0,'external imports must not call a local PDF preview API');
  await render({...props,current:local,changed:local});
  assert.equal(calls.length,1,'returning to local parsing must fetch a real preview');
  await render({...props,current:external,changed:local});
  assert.equal(calls.length,1,'a saved external baseline also cannot use local previews');
  await render({...props,current:local,changed:local});
  assert.equal(calls.length,2,'a stale external snapshot must never be fetched during debounce');
  assert.ok(calls.every(body=>body.current.op==='pymupdf' && body.changed.op==='pymupdf'));
  const chunks=op=>({levels:[{name:'chunk',steps:[{op,params:{}}]}]}),chunkProps={stage:'chunking',workId:'fixture'};
  await render({...chunkProps,current:chunks('recursive'),changed:chunks('manual')});
  assert.equal(calls.length,2,'imported chunk lists must not call the automatic chunk preview');
  await render({...chunkProps,current:chunks('recursive'),changed:chunks('recursive')});
  assert.equal(calls.length,3,'returning to a local chunker must fetch a real preview');
  assert.equal(calls[2].stage,'chunking');
  for(const slot of slots)slot?.cleanup?.();
  console.log('external import/local preview request transitions: passed');
})().finally(()=>Object.assign(React,original)).catch(error=>{console.error(error);process.exitCode=1;});
