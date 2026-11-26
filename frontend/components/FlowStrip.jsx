import { useRef } from 'react';
import { Term } from './Glossary.jsx';
import { api } from '../lib/api.js';
import { useAsync } from '../lib/hooks.js';
import { numberStory } from '../lib/number-story.js';
export function FlowStrip({stage,record,traceId,title="이 결과가 지나온 길"}) {
  const remembered=useRef(null);
  if(record)remembered.current=record;
  const chosen=record || remembered.current;
  const id=chosen?.record_id,kind=chosen?.kind;
  const story=useAsync(signal=>api('/learning/journey',{signal,query:{stage,kind,record_id:id,trace_id:traceId}}),[stage,kind,id,traceId],{enabled:Boolean(traceId || (id && (!chosen.status || chosen.status==='done'))),keep:false});
  const c=story.data?.counts || {};
  const unavailable=story.data?.available===false || (!traceId && !id);
  const show=value=>value==null?'확인 중':Number(value).toLocaleString('ko');
  if(!id && !traceId && new URLSearchParams(location.search).has("q"))return null;
  return <section className="flow-strip" aria-label="이 결과가 지나온 전체 흐름" aria-busy={story.loading}>
    <h2>{title}</h2>{unavailable && <p className="small faint">계보를 찾을 수 없어요. 결과 원문이나 만든 과정에서 확인해 주세요.</p>}<ol hidden={unavailable}>
      <li><Term name="parse"/><span>PDF {show(c.docs)}개 · {show(c.pages)}쪽</span></li>
      <li><Term name="chunking"/><span>{c.chunks==null && story.data?'다음에는 찾기 좋은 조각으로 나눠요':numberStory('chunks',c.chunks)}</span></li>
      <li><Term name="embed"/><span>{c.vectors==null && story.data?'조각을 나누면 검색용 숫자로 바꿔요':numberStory('vectors',c.vectors)}</span></li>
      <li><Term name="top_k"/><span>{c.top_k==null?'질문할 때 후보를 골라요':numberStory('top_k',c.top_k)}</span></li>
      <li><Term name="generation"/><span>근거를 모아 답을 써요</span></li>
    </ol><p className="flow-count-note small faint">{story.data?.count_note || (story.error?'계보 일부를 확인하지 못했어요. 결과의 기술 정보에서 확인해 주세요.':'')}</p>
  </section>;
}
