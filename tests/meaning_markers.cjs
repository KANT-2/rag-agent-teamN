const assert=require('node:assert/strict');
const {buildSync}=require('esbuild');
const output=buildSync({stdin:{contents:`
 import {createElement as h} from 'react';
 import {renderToStaticMarkup} from 'react-dom/server';
 import {MeaningMap} from './frontend/components/EmbeddingLearning.jsx';
 import {MEANING_MARKERS} from './frontend/lib/meaning-markers.js';
 const points=Array.from({length:4},(_,i)=>({id:String(i),document:'manual-'+i+'.pdf',pages:[2],x:i,y:i,text:'manual'}));
 export const html=renderToStaticMarkup(h(MeaningMap,{data:{points},selected:0,select:()=>{}}));
 export const markers=MEANING_MARKERS.slice(0,4);
`,resolveDir:process.cwd()},bundle:true,platform:'node',format:'cjs',jsx:'automatic',write:false});
const mod={exports:{}};
new Function('require','module','exports',output.outputFiles[0].text)(require,mod,mod.exports);
const {html,markers}=mod.exports;
assert.equal(new Set(markers.map(marker=>marker.color)).size,4);
assert.equal(new Set(markers.map(marker=>marker.shape)).size,4);
assert.equal((html.match(/class="meaning-point"/g)||[]).length,4);
for(const marker of markers) {
  assert.ok(html.includes(`data-shape="${marker.shape}"`));
  assert.equal(html.split(`fill:${marker.color}`).length-1,2,'point and legend use the same marker');
}
console.log('meaning map category colours, shapes and legend: passed');
