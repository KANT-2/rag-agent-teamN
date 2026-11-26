import { explanation, plain, WORKFLOW_KEYS, LINES } from '../../lib/glossary.js';
import { workHref } from './work-api.js';

/**
 * 작업 노선도. 넓은 화면에서는 질문 노선 열 개 역을 끊김 없는 한 줄로 놓고,
 * 준비 노선 세 역을 질문 노선 앞 세 역 위에 같은 간격으로 놓아 '검색용 변환'에서 '뜻으로 찾기'로 환승선을 내린다.
 * 좁은 화면에서는 두 노선을 세로로 놓는다(두 줄로 꺾지 않는다).
 */
export function WorkMap({ work, workId, stage, runningStage }) {
  const readOnly = work?.can_edit === false;
  const station = key => {
    const done = work?.completed.includes(key), runnable = ['parse','chunking','embed','generation'].includes(key);
    const ready = runnable && !readOnly && work?.ready.includes(key);
    const status = key === runningStage ? '지금 지나고 있어요' : done ? '끝남' : readOnly ? '설정과 결과 보기' : !runnable ? '기본값 그대로' : ready ? '지금 실행할 수 있어요' : '앞 단계가 끝나야 해요';
    return <li key={key} data-state={key === runningStage ? 'running' : done ? 'done' : ready ? 'ready' : 'waiting'}>
      <a href={workHref(workId, key)} aria-current={(runningStage || stage) === key ? 'step' : undefined} data-tip={explanation(key)}>
        <span className="work-station" aria-hidden="true" /><span className="work-station-name">{plain(key)}</span><small>{status}</small>
      </a>
    </li>;
  };
  return <nav aria-label="작업 단계" className="work-map">
    <div className="work-lines">
      <h2 className="small work-line-label prep">{LINES.prep}</h2>
      <ol className="work-steps prep" id="work-steps">{WORKFLOW_KEYS.slice(0, 3).map(station)}</ol>
      <span className="work-transfer" aria-hidden="true" />
      <h2 className="small work-line-label question">{LINES.question}</h2>
      <ol className="work-steps question">{WORKFLOW_KEYS.slice(3).map(station)}</ol>
    </div>
    <p className="small work-map-legend">{readOnly
      ? "● 끝남 · ○ 아직 · 역을 누르면 그 역의 설정과 결과가 아래에 열려요."
      : "● 끝남 · ◎ 지금 실행할 수 있어요 · ○ 아직 · 역을 누르면 아래에 열려요."}</p>
  </nav>;
}
