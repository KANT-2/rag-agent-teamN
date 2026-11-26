/* Real reflection hooks and save handler, without a browser or TestClient. */
const assert=require('node:assert/strict'),React=require('react'),{buildSync}=require('esbuild');
const original={...React};let slots=[],cursor=0,effects=[],dirty=true;
const changed=(a,b)=>!a || !b || a.length!==b.length || a.some((v,i)=>!Object.is(v,b[i]));
React.useState=initial=>{const i=cursor++;if(!slots[i])slots[i]={value:typeof initial==='function'?initial():initial};return [slots[i].value,next=>{const value=typeof next==='function'?next(slots[i].value):next;if(!Object.is(value,slots[i].value)){slots[i].value=value;dirty=true;}}];};
React.useMemo=(fn,deps)=>{const i=cursor++;if(!slots[i] || changed(slots[i].deps,deps))slots[i]={value:fn(),deps};return slots[i].value;};
React.useCallback=(fn,deps)=>React.useMemo(()=>fn,deps);React.useRef=value=>React.useMemo(()=>({current:value}),[]);
React.useSyncExternalStore=(_,get)=>get();
React.useEffect=(fn,deps)=>{const i=cursor++;if(!slots[i] || changed(slots[i].deps,deps)){const prior=slots[i];slots[i]={deps};effects.push(()=>{prior?.cleanup?.();slots[i].cleanup=fn();});}};
const built=buildSync({stdin:{contents:'export {ExperimentReflection} from "./frontend/components/ExperimentReflection.jsx";export {session} from "./frontend/lib/api.js";',resolveDir:process.cwd()},bundle:true,platform:'node',format:'cjs',jsx:'automatic',external:['react','react/jsx-runtime','react-dom'],write:false});
const loaded={exports:{}};new Function('require','module','exports',built.outputFiles[0].text)(require,loaded,loaded.exports);
const calls=[];global.fetch=async(url,options={})=>{calls.push({url,method:options.method,body:options.body && JSON.parse(options.body)});return new Response(JSON.stringify(url.endsWith('/notes')?[]:{}));};
const request={data:{experiment:{experiment_id:'fixture'},note:{revision:3,content:{hypothesis:'처음 가설',expected_result:'기존 예상',evidence:[]}}},reload(){},set(){},error:null};
const find=(tree,predicate)=>{if(!tree || typeof tree!=='object')return null;if(Array.isArray(tree)){for(const n of tree){const found=find(n,predicate);if(found)return found;}return null;}return predicate(tree)?tree:find(tree.props?.children,predicate);};
async function render(){let tree;dirty=true;for(let turn=0;turn<30;turn++){if(dirty){dirty=false;cursor=0;effects=[];tree=loaded.exports.ExperimentReflection({experiment:{experiment_id:'fixture'},request});effects.forEach(fn=>fn());}await new Promise(setImmediate);if(!dirty)return tree;}assert.fail('reflection must settle');}
(async()=>{loaded.exports.session.set({profile:{account:'local',display_name:'함께 실험하는 수달'}});let tree=await render();
find(tree,n=>n.props?.label==='가설에 대한 내 판단').props.children.props.onChange({target:{value:'inconclusive'}});
find(tree,n=>n.props?.label==='이 설정은 어떻게 할까요?').props.children.props.onChange({target:{value:'hold'}});
tree=await render();await find(tree,n=>n.props?.children==='내 판단 저장').props.onClick();
assert.equal(calls.filter(c=>c.url.endsWith('/fixture/note') && c.method!=='PUT').length,0,'shared note state must not trigger a second GET');
const body=calls.find(c=>c.method==='PUT').body;assert.equal(body.author,'local');assert.equal(body.base_revision,3);assert.equal(body.hypothesis,'처음 가설');assert.equal(body.expected_result,'기존 예상');assert.equal(body.decision,'hold');assert.equal(body.verdict,'inconclusive');
console.log(JSON.stringify(body));})().finally(()=>Object.assign(React,original)).catch(error=>{console.error(error);process.exitCode=1;});
