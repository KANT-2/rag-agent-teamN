const assert=require('node:assert/strict');
const {buildSync}=require('esbuild');
const React=require('react');
let saved=null, dependencies, cleanup, scheduledEffect, frames=new Map(), nextFrame=0;
React.useState=initial=>[saved ?? initial,value=>{saved=value;}];
React.useEffect=(effect,deps)=>{
  if(!dependencies || deps.some((value,i)=>!Object.is(value,dependencies[i]))) {
    cleanup?.();dependencies=deps;scheduledEffect=effect;
  }
};
global.requestAnimationFrame=fn=>{frames.set(++nextFrame,fn);return nextFrame;};
global.cancelAnimationFrame=id=>frames.delete(id);
const built=buildSync({stdin:{contents:'export * from "./frontend/lib/initial-reveal.js";',resolveDir:process.cwd()},bundle:true,platform:'node',format:'cjs',write:false,external:['react']});
const mod={exports:{}};
new Function('require','module','exports',built.outputFiles[0].text)(require,mod,mod.exports);
const render=(identity,ready)=>{
  const value=mod.exports.useInitialReveal(identity,ready);
  if(scheduledEffect){const run=scheduledEffect;scheduledEffect=null;cleanup=run();}
  return value;
};
const frame=()=>{const current=[...frames.values()];frames.clear();current.forEach(fn=>fn());};
assert.equal(render('A/peer',false),false,'A alone cannot reveal a pending comparison');
assert.equal(frames.size,0);
assert.equal(render('A/peer',true),false);
frame();assert.equal(render('A/peer',true),false,'one frame is reserved for child layout');
frame();assert.equal(render('A/peer',true),true);
assert.equal(render('A/peer',false),true,'background refresh keeps existing content visible');
assert.equal(render('B',true),false);frame();
assert.equal(render('C',false),false);frame();
assert.equal(render('C',false),false,'a late frame from the old selection cannot reveal a new one');
assert.equal(render('empty',true),false);frame();frame();
assert.equal(render('empty',true),true,'empty state uses the same initial layout settling');
console.log('initial comparison reveal, refresh and stale-selection cancellation: passed');
