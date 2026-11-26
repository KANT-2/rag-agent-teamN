import { plain, WORKFLOW_KEYS } from '../../lib/glossary.js';
import { workHref } from './work-api.js';

export function WorkMap({ work, workId, stage, runningStage }) {
  const station = key => {
    const done = work?.completed.includes(key);
    const running = key === runningStage;
    return <li key={key} data-state={running ? 'running' : done ? 'done' : 'waiting'}>
      <a href={workHref(workId, key)} aria-current={stage === key ? 'step' : undefined}>
        <span>{plain(key)}</span>
        {(running || done) && <small>{running ? '실행 중' : '완료'}</small>}
      </a>
    </li>;
  };
  return <nav aria-label="작업 단계" className="work-stage-list">
    <div><span className="work-stage-group">데이터 준비</span><ol id="work-steps">{WORKFLOW_KEYS.slice(0, 3).map(station)}</ol></div>
    <div><span className="work-stage-group">검색과 답변</span><ol>{WORKFLOW_KEYS.slice(3).map(station)}</ol></div>
  </nav>;
}
