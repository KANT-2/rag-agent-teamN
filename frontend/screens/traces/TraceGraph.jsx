import { explanation, plain } from '../../lib/glossary.js';
import { stageKind, stageLabel } from '../../lib/labels.js';
const roots=new Set(['rag_pipeline','workbench_step','build_index']);
export function TraceGraph({ stages, selected, onSelect, operatorLabel, learning }) {
  const nodes=stages.map((stage,index)=>({...stage,index})).filter(stage=>!roots.has(stageKind(stage.stage_name)));
  const total=Math.max(1,...stages.filter(stage=>!stage.parent_stage_id).map(stage=>stage.duration_ms || 0));
  const groups=[];
  for (const node of nodes) {
    const kind=stageKind(node.stage_name);
    if (kind==='bm25_retrieval' && groups.at(-1)?.[0] && stageKind(groups.at(-1)[0].stage_name)==='dense_retrieval') groups.at(-1).push(node);
    else groups.push([node]);
  }
  const slowest=nodes.reduce((best,node)=>(node.duration_ms||0)>(best?.duration_ms||0)?node:best,null);
  return <div id="trace-graph" className="chart trace-graph" role="region" tabIndex={0} aria-label="실행 노선, 왼쪽에서 오른쪽으로 읽어요">
    {slowest && <p className="trace-time-story">{stageLabel(slowest.stage_name,operatorLabel)}가 전체 {(total/1000).toFixed(2)}초 중 {(slowest.duration_ms/1000).toFixed(2)}초({Math.min(100,Math.round(slowest.duration_ms/total*100))}%)를 썼어요.</p>}
    <ol className="trace-route">{groups.map((group,i)=><li key={i} className="trace-route-group">{group.map(node=>{
      const kind=stageKind(node.stage_name),station=learning?.stations.find(item=>item.stage_id===node.stage_id);
      const percent=Math.min(100,Math.round((node.duration_ms||0)/total*100));
      return <button key={node.stage_id} type="button" className={`trace-node${node.status==='error'?' err':''}${node.index===selected?' selected':''}`} data-code={node.stage_name} aria-pressed={node.index===selected} data-tip={explanation(kind) || stageLabel(node.stage_name,operatorLabel)} onClick={()=>onSelect(node.index)}>
        <span className="trace-station-ring" aria-hidden="true"/><strong>{stageLabel(node.stage_name,operatorLabel)}</strong><span>{((node.duration_ms||0)/1000).toFixed(2)}초 · {percent}%</span><span>{station?.summary_text || (node.status==='error'?'여기서 멈췄어요.':'출력을 확인해요.')}</span>
      </button>;
    })}</li>)}</ol>
    <p className="note">모든 역을 왼쪽에서 오른쪽으로 읽어요. 뜻과 단어로 찾기는 나란한 두 선로예요. 옆으로 움직여 다음 역을 봐요.</p>
  </div>;
}
