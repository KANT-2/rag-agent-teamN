const assert=require('node:assert/strict');
const {buildSync}=require('esbuild');
const source=buildSync({stdin:{contents:`
  import {createElement as h} from 'react';
  import {renderToStaticMarkup} from 'react-dom/server';
  import {FilterChip} from './frontend/components/form.jsx';
  export const checked=renderToStaticMarkup(h(FilterChip,{id:'trace-errors',name:'err',tone:'stop',defaultChecked:true},'멈춤'));
  export const unchecked=renderToStaticMarkup(h(FilterChip,{id:'trace-wrong',tone:'miss'},'정답 놓침'));
`,resolveDir:process.cwd()},bundle:true,jsx:'automatic',platform:'node',format:'cjs',write:false});
const mod={exports:{}};new Function('require','module','exports',source.outputFiles[0].text)(require,mod,mod.exports);
const {checked,unchecked}=mod.exports;
assert.match(checked,/<label class="filter-chip" data-tone="stop" for="trace-errors">/);
assert.match(checked,/<input[^>]*id="trace-errors"[^>]*type="checkbox"[^>]*checked=""/);
assert.match(checked,/<span>멈춤<\/span>/);
assert.match(unchecked,/<input[^>]*id="trace-wrong"[^>]*type="checkbox"/);
assert.doesNotMatch(unchecked,/checked=|role="button"/);
