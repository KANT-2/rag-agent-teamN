import { explanation, plain } from '../../lib/glossary.js';
import { stageKind, stageLabel } from '../../lib/labels.js';
const roots=new Set(['rag_pipeline','workbench_step','build_index']);
export function TraceGraph({ stages, selected, onSelect, operatorLabel, learning }) {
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
  return <div id="trace-graph" className="chart trace-graph" role="region" tabIndex={0} aria-label="실행 노선, 넓은 화면에서는 왼쪽부터 좁은 화면에서는 위부터 읽어요">
    {slowest && <p className="trace-time-story">{stageLabel(slowest.stage_name,operatorLabel)}가 전체 {(total/1000).toFixed(2)}초 중 {(slowest.duration_ms/1000).toFixed(2)}초({Math.min(100,Math.round(slowest.duration_ms/total*100))}%)를 썼어요.</p>}
    <ol className={`trace-route${groups.length>12?' trace-route-vertical':''}`} style={{'--trace-stops':groups.length}}>{groups.map((group,i)=><li key={i} className={`trace-route-group ${group.length>1?'trace-parallel':''}`}><span className="trace-route-order">{group.length>1 ? "두 방법으로 찾아요" : `${i+1}번 역`}</span>{group.map(node=>{
      const kind=stageKind(node.stage_name),station=learning?.stations.find(item=>item.stage_id===node.stage_id);
      const percent=Math.min(100,Math.round((node.duration_ms||0)/total*100));
      return <button key={node.stage_id} type="button" className={`trace-node${node.status==='error'?' err':''}${node.index===selected?' selected':''}`} data-code={node.stage_name} data-slowest={node.stage_id===slowest?.stage_id?"true":undefined} aria-pressed={node.index===selected} data-tip={explanation(kind) || stageLabel(node.stage_name,operatorLabel)} onClick={()=>onSelect(node.index)}>
        <span className="trace-station-ring" aria-hidden="true"/><strong>{stageLabel(node.stage_name,operatorLabel)}</strong>{node.stage_id===slowest?.stage_id && <small>가장 오래 걸린 역</small>}<span>{((node.duration_ms||0)/1000).toFixed(2)}초 · {percent}%</span>{(station?.summary_text || node.status==='error') && <span>{node.status==='error'?'여기서 멈췄어요.':station.summary_text}</span>}
      </button>;
    })}</li>)}</ol>
  </div>;
}
