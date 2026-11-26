const assert=require('node:assert/strict');
const {buildSync}=require('esbuild');
const React=require('react'),{renderToStaticMarkup}=require('react-dom/server');
const built=buildSync({stdin:{contents:'export {WorkMap} from "./frontend/screens/workbench/WorkMap.jsx";',resolveDir:process.cwd()},bundle:true,platform:'node',format:'cjs',jsx:'automatic',external:['react','react/jsx-runtime'],write:false});
const mod={exports:{}};new Function('require','module','exports',built.outputFiles[0].text)(require,mod,mod.exports);
for(const can_edit of [false,true]) {
 const html=renderToStaticMarkup(React.createElement(mod.exports.WorkMap,{work:{can_edit,ready:['parse'],completed:[]},workId:'w'}));
 assert.equal(html.includes('지금 실행할 수 있어요'),can_edit,'legend and station availability must match edit permission');
 assert.equal(html.includes('data-state="ready"'),can_edit);
}
