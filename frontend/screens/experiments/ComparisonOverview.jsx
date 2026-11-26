import { metricStory } from '../../lib/metric-story.js';
import { creatorLabel, displayName, fmtTime } from '../../lib/format.js';
import { SearchInput, NoSearchResults } from '../../components/SearchInput.jsx';
import { StatusTag } from '../../components/ui.jsx';
import { plain } from '../../lib/glossary.js';
import { changedFieldLines } from '../../lib/labels.js';

/** A/B 두 실험의 설정 이름에서 달라진 것만 한 줄로 */
function changedText(a, b) {
  const fields = b?.parent_experiment_id === a?.experiment_id ? changedFieldLines(b.changed_fields) : [];
  return fields.length ? fields.slice(0,2).join(' / ') + (fields.length > 2 ? ` 외 ${fields.length-2}개` : '') : null;
}

function resultText(exp, peer) {
  if (!exp) return '';
  if (exp.status !== 'done') return null;
  return metricStory(exp, peer).at(-1);
}

/** 실험(A/B 짝은 한 줄)과 작업에서 했던 비교를 한 목록으로 만든다. */
export function comparisonRows(experiments, legacy) {
  const byId = new Map(experiments.map(exp => [exp.experiment_id,exp]));
  const edges = new Set(), used = new Set(), rows = [];
  const addPair = (a,b) => {
    const key = `${a.experiment_id}:${b.experiment_id}`;
    if (edges.has(key)) return;
    edges.add(key);used.add(a.experiment_id);used.add(b.experiment_id);
    const statuses = [a.status,b.status];
    const status = ['failed','running','queued','created','cancelled'].find(value => statuses.includes(value));
    const strip = value => displayName(value.replace(/\s*[·/]\s*[AB]$/, ''));
    const left = strip(a.name),right = strip(b.name);
    rows.push({key,kind:'pair',name:left === right ? left : `${left} / ${right}`,changed:changedText(a,b),a,b,
      result:status ? null : resultText(b,a),status,owner:b,when:b.created_at,open:{exp:b.experiment_id,cmp:a.experiment_id}});
  };
  for (const exp of experiments) {
    const comparison = exp.notes?.comparison,peer = comparison && byId.get(comparison.peer);
    if (peer && comparison.position === 1) addPair(peer,exp);
  }
  for (const exp of experiments) {
    const comparison = exp.notes?.comparison,peer = comparison && byId.get(comparison.peer);
    if (peer && comparison.position === 0 && !used.has(exp.experiment_id)) addPair(exp,peer);
  }
  for (const exp of experiments) if (!used.has(exp.experiment_id)) rows.push({key:exp.experiment_id,kind:'single',name:exp.name,a:exp,
    changed:null,result:resultText(exp),status:exp.status === 'done' ? null : exp.status,owner:exp,when:exp.created_at,open:{exp:exp.experiment_id,cmp:''}});
  for (const work of legacy || []) rows.push({key:`work:${work.work_id}`,kind:'work',name:displayName(work.name),
    changed:work.changed_stages?.map(plain).join(', '),result:null,owner:work,when:work.updated_at,work});
  return rows.sort((x,y) => String(y.when || '').localeCompare(String(x.when || '')));
}

export function ComparisonOverview({ rows, search, ready, onOpen, onRescore }) {
  const query = search.query.toLocaleLowerCase();
  const visible = rows.filter(row => !query || [row.name, row.changed, creatorLabel(row.owner)].some(text => text?.toLocaleLowerCase().includes(query)));
  return <div className="comparison-overview">
    {rows.length > 0 && <div className="overview-tools">
      <SearchInput id="exp-search" search={search} placeholder="이름  바꾼 설정  닉네임" />
      <span className="small faint">비교 {rows.length}개</span>
    </div>}
    {ready && rows.length === 0 && <div className="empty"><h2>저장된 실험이 없습니다.</h2><p>새 실험을 만들고 같은 질문에 대한 설정별 성능을 비교하세요.</p></div>}
    {rows.length > 0 && <table className="comparison-table">
      <thead><tr><th scope="col">실험  바꾼 설정</th><th scope="col">결과 (정답 근거 Hit@5)</th><th scope="col">작성자  실행 시각</th><th scope="col"><span className="sr-only">열기</span></th></tr></thead>
      <tbody>{visible.map(row => <tr key={row.key} className={row.kind === 'work' ? 'from-work' : undefined}
          onClick={event => { if (event.target.closest('a,button')) return; row.kind === 'work' ? (location.href = `/rag-work?work=${encodeURIComponent(row.work.work_id)}`) : onOpen(row.open); }}>
        <th scope="row"><span className="cmp-name">{displayName(row.name)}</span>
          {row.changed && <span className="cmp-changed">{row.changed}</span>}
          {row.kind === 'work' && <span className="cmp-origin">작업에서 한 비교  <a href={`/rag-work?work=${encodeURIComponent(row.work.baseline_id)}`}>비교 전</a> / <a href={`/rag-work?work=${encodeURIComponent(row.work.work_id)}`}>바꾼 쪽</a></span>}</th>
        <td className="cmp-result">{row.a?.summary?.['hit@5'] != null && <div className="comparison-scores"><strong>A {(row.a.summary['hit@5']*100).toFixed(1)}%</strong>{row.b?.summary?.['hit@5'] != null && <strong>B {(row.b.summary['hit@5']*100).toFixed(1)}%</strong>}</div>}{row.result ? row.result : row.status ? <StatusTag status={row.status} /> : <span className="faint">{row.kind === 'work' ? '아직 같은 질문으로 채점하지 않았어요' : '채점 결과가 없어요'}</span>}</td>
        <td className="cmp-who">{creatorLabel(row.owner)}<br /><span className="faint">{fmtTime(row.when)}</span></td>
        <td className="cmp-action">{row.kind === 'work'
          ? <button type="button" className="link-btn" onClick={() => onRescore(row.work.work_id)}>같은 질문으로 채점</button>
          : <button type="button" className="link-btn" onClick={() => onOpen(row.open)}>열기</button>}</td>
      </tr>)}</tbody>
    </table>}
    {rows.length > 0 && !visible.length && <NoSearchResults search={search} />}
  </div>;
}
