import { useEffect } from 'react';
import { api } from '../lib/api.js';
import { useAsync } from '../lib/hooks.js';
import { Button,LoadState } from './ui.jsx';
import { OPTION_COPY } from '../lib/option-copy.js';
export function experimentChangeText(changes) {
  const entries=Object.entries(changes || {}),row=entries.find(([path])=>Object.hasOwn(OPTION_COPY,path.split('.').at(-1))) || entries[0];
  if(!row)return '처음 고른 설정';
  const [path,values]=row,name=OPTION_COPY[path.split('.').at(-1)]?.[0] || '설정';
  return `${name}: ${String(values[0]).slice(0,30)} → ${String(values[1]).slice(0,30)}`;
}
export function ExperimentProgress({experiment,repeat,onSettled}) {
  const state=useAsync(signal=>api(`/learning/experiments/${experiment.experiment_id}/history`,{signal}),[experiment.experiment_id,experiment.status],{keep:false});
  useEffect(()=>{onSettled?.(Boolean(state.data?.experiment_id===experiment.experiment_id || state.error));},[state.data,state.error,experiment.experiment_id,onSettled]);
  const rows=state.data?.records || [],scored=rows.filter(row=>row.hit5!=null);
  const x=i=>30+i*540/Math.max(1,rows.length-1),y=rate=>150-rate*120;
  return <section className="experiment-progress journey-card line-compare" aria-label="실험실 점수 기록">
    <div className="block-head"><h2>같은 질문으로 점수 올리기</h2><Button className="btn btn-primary" onClick={repeat}>하나만 바꿔 다시 실험</Button></div>
    <p className="note">공식 제출과 별개인 실험실 기록이에요. 같은 질문 세트의 최근 {state.data?Math.min(state.data.total,200):'…'}개를 시간순으로 봐요.</p>
    <div className="score-chart"><svg viewBox="0 0 600 180" role="group" aria-label="실험별 정답 근거를 찾은 비율"><path d="M30 20V150H580" fill="none" stroke="var(--rule-strong)"/>
      <polyline points={rows.map((row,i)=>row.hit5==null?'':`${x(i)},${y(row.hit5)}`).filter(Boolean).join(' ')} fill="none" stroke="var(--line-compare)" strokeWidth="3"/>
      {rows.map((row,i)=>row.hit5!=null?<a key={row.experiment_id} href={`/experiments?exp=${row.experiment_id}`} data-tip={`${row.name} · ${experimentChangeText(row.changes)}`} aria-label={`${row.name}, 정답 근거 ${Math.round(row.hit5*row.n)}/${row.n}, ${experimentChangeText(row.changes)}${state.data.best===row.experiment_id?', 최고 기록':''}`}><circle cx={x(i)} cy={y(row.hit5)} r={state.data.best===row.experiment_id?8:5} fill="var(--line-compare)"/><text x={x(i)} y={170} textAnchor="middle">{i+1}</text>{state.data.best===row.experiment_id && <text x={x(i)} y={Math.max(14,y(row.hit5)-14)} textAnchor="middle">★ 최고</text>}</a>:<text key={row.experiment_id} x={x(i)} y={150} data-tip={`${row.name} · ${experimentChangeText(row.changes)}`} aria-label={`${row.name}, 채점 기록 없음`}>×</text>)}
    </svg></div>
    <p className="score-chart-caption">{scored.length?'점을 고르면 바꾼 설정과 결과를 다시 볼 수 있어요.':'채점이 끝나면 이 자리에 첫 점수가 생겨요.'}</p>
    <LoadState error={state.error} retry={state.reload}/>
  </section>;
}
