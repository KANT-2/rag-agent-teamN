import { explanation, plain, WORKFLOW_KEYS, LINES } from '../../lib/glossary.js';
import { workHref } from './work-api.js';
export function WorkMap({ work, workId, stage, runningStage }) {
  return <nav aria-label="작업 단계" className="work-map">
    <p className="small">역을 눌러 설정과 결과를 봐요. 답 쓰기를 실행하면 질문 노선 전체가 함께 움직여요.</p>
    {[['prep',WORKFLOW_KEYS.slice(0,3)],['question',WORKFLOW_KEYS.slice(3)]].map(([line,keys]) => <section key={line} className={line}>
      <h2 className="small">{LINES[line]}</h2><ol className="work-steps" id={line === 'prep' ? 'work-steps' : undefined}>{keys.map(key => {
        const done = work?.completed.includes(key), runnable = ['parse','chunking','embed','generation'].includes(key);
        const status = key === runningStage ? '지금 지나고 있어요' : done ? '끝남' : work?.can_edit===false ? '설정과 결과를 볼 수 있어요' : !runnable ? '기본값 그대로 써요' : work?.ready.includes(key) ? '지금 실행할 수 있어요' : '앞 단계가 끝나야 해요';
        return <li key={key} data-state={done ? 'done' : runnable && work?.can_edit!==false && work?.ready.includes(key) ? 'ready' : 'waiting'}><a href={workHref(workId,key)} aria-current={(runningStage || stage) === key ? 'step' : undefined} data-tip={explanation(key)}><span className="work-station" aria-hidden="true" /><span>{plain(key)}</span><small>{status}</small></a></li>;
      })}</ol>
    </section>)}
    <p className="small work-map-legend">● 끝남 · ◎ 지금 실행할 수 있어요 · ○ 앞 단계가 끝나야 해요 · 기본값 그대로 써요: 답 쓰기에서 함께 실행해요.</p>
  </nav>;
}
