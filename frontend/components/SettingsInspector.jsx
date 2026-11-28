import { Empty } from "./ui.jsx";
import {useState} from 'react';
import {Field,Select} from './form.jsx';
import {StructuredData} from './ResultData.jsx';
const labels={parse:'문서 파싱',chunking:'청킹',indexes:'임베딩',query:'질문 처리',retrieval:'검색',post:'재정렬·후처리',context:'근거 선택',prompt:'프롬프트',generation:'답변 생성',validation:'출처 검증',cache:'캐시 정책'};
function steps(key,value){
 if(key==='chunking')return [{name:'문서 구성',...value.stream},...(value.levels||[]).flatMap(l=>(l.steps||[]).map((s,i)=>({name:`${l.name} · ${i+1}`, ...s})))].filter(s=>s.op);
 if(key==='indexes')return (value||[]).flatMap(i=>[{name:i.name+' · 검색 본문',...i.represent},{name:i.name+' · 임베딩',...i.embedder}]).filter(s=>s.op);
 if(key==='retrieval')return (Array.isArray(value)?value:Object.values(value||{})).flatMap(s=>[...(s.retrievers||[]).map(r=>({name:s.name,...r})),...(s.fuse?[{name:s.name,...s.fuse}]:[])]);
 return (Array.isArray(value)?value:[value]).filter(Boolean).map((s,i)=>typeof s==='object'?{name:s.name||`설정 ${i+1}`,...s}:{name:'설정',params:{value:s}});
}
export function SettingsInspector({config={},initial='parse'}){
 const choices=Object.keys(labels).filter(k=>config[k]);
 const [part,setPart]=useState(choices.includes(initial)?initial:choices[0]),[selected,setSelected]=useState(0);
 const list=steps(part,config[part]||{}),step=list[Math.min(selected,list.length-1)];
 if(!choices.length)return <Empty>이 자료에는 단계별 실행 설정이 포함되어 있지 않습니다.</Empty>;
 return <div className="settings-inspector"><div className="evidence-toolbar"><Field label="설정 단계"><Select value={part} onChange={e=>{setPart(e.target.value);setSelected(0);}}>{choices.map(k=><option key={k} value={k}>{labels[k]}</option>)}</Select></Field>{list.length>1&&<Field label="처리 순서"><Select value={selected} onChange={e=>setSelected(Number(e.target.value))}>{list.map((s,i)=><option value={i} key={i}>{s.name} · {s.op}</option>)}</Select></Field>}</div>
 {step&&<section className="settings-step"><div className="section-heading"><h3>{labels[part]}</h3><span className="subtle-badge">{step.op||step.name}</span></div><div className="reader-scroll"><StructuredData data={Object.fromEntries(Object.entries(step.params||step).filter(([k])=>!['content_ref','content','op','name'].includes(k)))}/></div></section>}
 </div>;
}
