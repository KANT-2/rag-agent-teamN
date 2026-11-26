import { explanation, plain } from '../../lib/glossary.js';
import { stageKind, stageLabel } from '../../lib/labels.js';
import { api } from '../../lib/api.js';
import { useAsync } from '../../lib/hooks.js';
const count=value=>Number(value).toLocaleString('ko');
/** 이 답이 쓴 준비 데이터: 문서 → 조각 → 검색용 숫자. 늦게 와도 자리는 그대로 두고 글자만 채운다. */
function PrepStation({ traceId }) {
  const story=useAsync(signal=>api('/learning/journey',{signal,query:{stage:'retrieval',trace_id:traceId}}),[traceId],{enabled:Boolean(traceId),keep:false});
  const c=story.data?.counts || {};
  const parts=[c.docs!=null && `PDF ${count(c.docs)}개${c.pages!=null?` · ${count(c.pages)}쪽`:''}`,c.chunks!=null && `조각 ${count(c.chunks)}개`,c.vectors!=null && `검색용 숫자 ${count(c.vectors)}개`].filter(Boolean);
  const text=story.loading?'확인 중…':parts.length?parts.join(' → '):'준비 기록을 찾지 못했어요.';
  return <li className="trace-route-group trace-prep-group"><div className="trace-route-nodes"><div className="trace-prep" data-line="prep">
    <span className="trace-station-ring" aria-hidden="true"/><strong>준비된 데이터</strong><span className="trace-node-summary">{text}</span><span className="trace-node-time trace-prep-note">미리 준비</span>
  </div></div></li>;
}
const roots=new Set(['rag_pipeline','workbench_step','build_index']);
export function TraceGraph({ stages, selected, onSelect, operatorLabel, learning, traceId }) {
  const nodes=stages.map((stage,index)=>({...stage,index})).filter(stage=>!roots.has(stageKind(stage.stage_name)));
  // Embeddings can be nested in dense retrieval in the recorded trace. Order
  // by recorded execution time, preserving source order for equal timestamps.
  nodes.sort((a,b)=>(Date.parse(a.start_time)||0)-(Date.parse(b.start_time)||0) || a.index-b.index);
  // A vector computation is nested inside dense retrieval in the stored trace,
  // but its output is the dense station's prerequisite on the learning route.
  for(const embedding of nodes.filter(node=>stageKind(node.stage_name)==='query_embedding')) {
    const parent=nodes.findIndex(node=>node.stage_id===embedding.parent_stage_id && stageKind(node.stage_name)==='dense_retrieval');
    const position=nodes.indexOf(embedding);
    if(parent>=0 && parent<position) { nodes.splice(position,1); nodes.splice(parent,0,embedding); }
  }
  const total=Math.max(1,...stages.filter(stage=>!stage.parent_stage_id).map(stage=>stage.duration_ms || 0));
  const begin=Math.min(...stages.map(stage=>Date.parse(stage.start_time)).filter(Number.isFinite));
  const at=node=>{const start=Date.parse(node.start_time);return Number.isFinite(start)&&Number.isFinite(begin)?Math.max(0,start-begin):0;};
  const groups=[];
  for (const node of nodes) {
    const kind=stageKind(node.stage_name);
    const previous=groups.at(-1)?.[0];
    if (['dense_retrieval','bm25_retrieval'].includes(kind) && previous &&
        ['dense_retrieval','bm25_retrieval'].includes(stageKind(previous.stage_name)) && kind!==stageKind(previous.stage_name) &&
        previous.parent_stage_id===node.parent_stage_id && previous.stage_name.split('/').slice(0,-1).join('/')===node.stage_name.split('/').slice(0,-1).join('/')) groups.at(-1).push(node);
    else groups.push([node]);
  }
  const slowest=nodes.reduce((best,node)=>(node.duration_ms||0)>(best?.duration_ms||0)?node:best,null);
  const line=kind=>['query_embedding','dense_retrieval','bm25_retrieval','fusion','rerank'].includes(kind)?'search':['context','prompt','generation','validation'].includes(kind)?'answer':'question';
  return <div id="trace-graph" className="chart trace-graph" role="region" tabIndex={0} aria-label="실행 흐름, 위에서 아래로 읽어요">
    {slowest && <p className="trace-time-story"><strong>{stageLabel(slowest.stage_name,operatorLabel)}</strong>가 전체 {(total/1000).toFixed(2)}초 중 <strong>{(slowest.duration_ms/1000).toFixed(2)}초({Math.min(100,Math.round(slowest.duration_ms/total*100))}%)</strong>를 썼어요.</p>}
    <div className="trace-timebar" aria-hidden="true">{nodes.map(node=>{const kind=stageKind(node.stage_name),pct=(node.duration_ms||0)/total*100;
      return <span key={node.stage_id} data-line={line(kind)} data-slowest={node.stage_id===slowest?.stage_id?"true":undefined} style={{flexGrow:Math.max(pct,0.4)}} title={`${stageLabel(node.stage_name,operatorLabel)} ${((node.duration_ms||0)/1000).toFixed(2)}초`}>{pct>=12 && <em>{stageLabel(node.stage_name,operatorLabel)} {((node.duration_ms||0)/1000).toFixed(2)}초</em>}</span>;})}</div>
    <p className="trace-time-note small faint">아래 막대 한 줄이 전체 {(total/1000).toFixed(2)}초예요. 막대가 놓인 자리가 시작한 때, 길이가 걸린 시간이에요.</p>
    <ol className="trace-route trace-steps">{traceId && <PrepStation traceId={traceId}/>}{groups.map((group,i)=><li key={i} className={`trace-route-group ${group.length>1?'trace-parallel':''}`}>
      {group.length>1 && <span className="sr-only">두 방법으로 동시에 찾아요</span>}
      <div className="trace-route-nodes">{group.map(node=>{
        const kind=stageKind(node.stage_name),station=learning?.stations.find(item=>item.stage_id===node.stage_id);
        const percent=Math.min(100,Math.round((node.duration_ms||0)/total*100));
        const width=Math.max(Math.min(100,(node.duration_ms||0)/total*100),0.8),left=Math.min(100-width,at(node)/total*100);
        return <button key={node.stage_id} type="button" data-line={line(kind)} className={`trace-node${node.status==='error'?' err':''}${node.index===selected?' selected':''}`} data-code={node.stage_name} data-slowest={node.stage_id===slowest?.stage_id?"true":undefined} aria-pressed={node.index===selected} data-tip={explanation(kind) || stageLabel(node.stage_name,operatorLabel)} onClick={()=>onSelect(node.index)}>
          <span className="trace-station-ring" aria-hidden="true"/>
          <strong>{stageLabel(node.stage_name,operatorLabel)}</strong>
          <span className="trace-node-summary">{node.status==='error'?'여기서 멈췄어요.':station?.summary_text || ''}</span>
          <span className="trace-node-time">{((node.duration_ms||0)/1000).toFixed(2)}초<small>{percent}%</small></span>
          <span className="trace-node-bar" aria-hidden="true" title={`${(at(node)/1000).toFixed(2)}초에 시작`}><i style={{left:`${left}%`,width:`${width}%`}}/></span>
        </button>;
      })}</div>
    </li>)}</ol>
  </div>;
}
