import { metricStory } from '../../lib/metric-story.js';
import { creatorLabel, fmtTime } from '../../lib/format.js';
import { STARTERS } from '../../lib/experiment-starters.js';
import { SearchInput, NoSearchResults } from '../../components/SearchInput.jsx';
import { StatusTag } from '../../components/ui.jsx';
import { plain } from '../../lib/glossary.js';

const STAGE_NAMES = { parse: '문서 읽기', chunking: '조각', embedding: '변환', retrieval: '찾기', rerank: '순위', answer: '답 모델' };

/** A/B 두 실험의 설정 이름에서 달라진 것만 한 줄로 */
function changedText(a, b) {
  const left = a?.notes?.comparison?.settings || {}, right = b?.notes?.comparison?.settings || {};
  const changed = Object.keys({ ...left, ...right }).filter(stage => left[stage] !== right[stage]);
  if (!changed.length) return null;
  return changed.map(stage => `${STAGE_NAMES[stage] || stage}: ${left[stage] ?? '기본'} → ${right[stage] ?? '기본'}`).join(' · ');
}

function resultText(exp, peer) {
  if (!exp) return '';
  if (exp.status !== 'done') return null;
  return metricStory(exp, peer).at(-1);
}

/** 실험(A/B 짝은 한 줄)과 작업에서 했던 비교를 한 목록으로 만든다. */
export function comparisonRows(experiments, legacy) {
  const byId = new Map(experiments.map(exp => [exp.experiment_id, exp]));
  const seen = new Set(), rows = [];
  for (const exp of experiments) {
    if (seen.has(exp.experiment_id)) continue;
    const comparison = exp.notes?.comparison, peer = comparison && byId.get(comparison.peer);
    if (peer) {
      seen.add(exp.experiment_id); seen.add(peer.experiment_id);
      const [a, b] = comparison.position === 0 ? [exp, peer] : [peer, exp];
      const pending = [a, b].find(item => item.status !== 'done');
      rows.push({ key: a.experiment_id, kind: 'pair', name: a.name.replace(/ · A$/, ''), changed: changedText(a, b),
        result: pending ? null : resultText(b, a), status: pending?.status, owner: a, when: a.created_at,
        open: { exp: a.experiment_id, cmp: b.experiment_id } });
    } else {
      seen.add(exp.experiment_id);
      rows.push({ key: exp.experiment_id, kind: 'single', name: exp.name, changed: null, result: resultText(exp),
        status: exp.status === 'done' ? null : exp.status, owner: exp, when: exp.created_at, open: { exp: exp.experiment_id, cmp: '' } });
    }
  }
  for (const pair of legacy || []) rows.push({ key: `work:${pair.work_id}`, kind: 'work', name: pair.name.replace(/ · 비교 B$/, ''),
    changed: pair.changed_stages?.length ? `바꾼 단계: ${pair.changed_stages.map(stage => plain(stage)).join(' · ')}` : pair.changed_stages ? '설정 차이 없음' : null, result: null, owner: pair, when: pair.updated_at, work: pair });
  return rows.sort((x, y) => String(y.when || '').localeCompare(String(x.when || '')));
}

export function ComparisonOverview({ rows, search, ready, onOpen, onCreate, onRescore }) {
  const query = search.query.toLocaleLowerCase();
  const visible = rows.filter(row => !query || [row.name, row.changed, creatorLabel(row.owner)].some(text => text?.toLocaleLowerCase().includes(query)));
  return <div className="comparison-overview">
    <p className="starter-line"><span className="faint">처음이면</span>
      {Object.entries(STARTERS).map(([key, item]) => <button key={key} type="button" className="link-btn" onClick={() => onCreate(key)}>{item.label.replace('와 ', ' vs ')} →</button>)}</p>
    {rows.length > 0 && <div className="overview-tools">
      <SearchInput id="exp-search" search={search} placeholder="이름 · 바꾼 설정 · 닉네임" />
      <span className="small faint">비교 {rows.length}개</span>
    </div>}
    {ready && rows.length === 0 && <div className="comparison-empty">
      <svg viewBox="0 0 480 90" aria-hidden="true"><path d="M25 45H100Q120 45 140 22H340Q360 45 380 45H455M100 45Q120 45 140 68H340Q360 45 380 45" fill="none" stroke="var(--line-compare)" strokeWidth="6" strokeLinecap="round"/>{[[25,45],[240,22],[240,68],[455,45]].map(([x,y])=><circle key={`${x}${y}`} cx={x} cy={y} r="8" fill="var(--surface)" stroke="var(--station-ink)" strokeWidth="3"/>)}</svg>
      <p>같은 질문을 두 설정에 보내 어느 쪽이 정답 근거를 더 잘 찾는지 봐요.</p>
    </div>}
    {rows.length > 0 && <table className="comparison-table">
      <thead><tr><th scope="col">비교</th><th scope="col">결과</th><th scope="col">누가 · 언제</th><th scope="col"><span className="sr-only">열기</span></th></tr></thead>
      <tbody>{visible.map(row => <tr key={row.key} className={row.kind === 'work' ? 'from-work' : undefined}
          onClick={event => { if (event.target.closest('a,button')) return; row.kind === 'work' ? (location.href = `/rag-work?work=${encodeURIComponent(row.work.work_id)}`) : onOpen(row.open); }}>
        <th scope="row"><span className="cmp-name">{row.name}</span>
          {row.changed && <span className="cmp-changed">{row.changed}</span>}
          {row.kind === 'work' && <span className="cmp-origin">작업에서 한 비교 · <a href={`/rag-work?work=${encodeURIComponent(row.work.baseline_id)}`}>비교 전</a> / <a href={`/rag-work?work=${encodeURIComponent(row.work.work_id)}`}>바꾼 쪽</a></span>}</th>
        <td className="cmp-result">{row.result ? row.result : row.status ? <StatusTag status={row.status} /> : <span className="faint">{row.kind === 'work' ? '아직 같은 질문으로 채점하지 않았어요' : '채점 결과가 없어요'}</span>}</td>
        <td className="cmp-who">{creatorLabel(row.owner)}<br /><span className="faint">{fmtTime(row.when)}</span></td>
        <td className="cmp-action">{row.kind === 'work'
          ? <button type="button" className="link-btn" onClick={() => onRescore(row.work.work_id)}>같은 질문으로 채점</button>
          : <button type="button" className="link-btn" onClick={() => onOpen(row.open)}>열기</button>}</td>
      </tr>)}</tbody>
    </table>}
    {rows.length > 0 && !visible.length && <NoSearchResults search={search} />}
  </div>;
}
