import { useEffect } from 'react';
import { Button } from './ui.jsx';
import { FriendlyError } from './FriendlyError.jsx';
import { api } from '../lib/api.js';
import { useAsync } from '../lib/hooks.js';
import { plain } from '../lib/glossary.js';
import { Term } from './Glossary.jsx';
import { LoadState } from './ui.jsx';
export function ExperimentInsight({experiment,comparison,onSuggest,onSettled}) {
  const identity=JSON.stringify([experiment.experiment_id,comparison?.experiment_id || '']);
  const request=useAsync(async signal=>({...await api(`/learning/experiments/${experiment.experiment_id}/insights`,{signal,query:{comparison:comparison?.experiment_id}}),identity}),[identity,experiment.status],{keep:false});
  useEffect(()=>{onSettled?.(Boolean(request.data?.identity===identity || request.error));},[request.data,request.error,identity,onSettled]);
  const data=request.data,judgement=data?.interpretation;
  return <section className="experiment-insight journey-card line-compare" aria-label="결과 판단" data-verdict={judgement?.state || 'unknown'}>
    <h2>결과를 이렇게 읽어요</h2>
    <div className="experiment-verdict"><strong>{({good:'근거를 더 잘 찾았어요',decide:'좋아졌지만 채택은 판단이 필요해요',revert:'이전 설정을 추천해요',same:'찾은 근거 수는 같아요',unknown:'판단할 결과를 기다려요'})[judgement?.state || 'unknown']}</strong><p>{judgement?.quality || '같은 질문으로 품질과 비용, 시간을 비교해요.'}</p><ul>{judgement?.tradeoffs.map(text=><li key={text}>{text}</li>)}</ul></div>
    <div className="experiment-losses"><h3>어느 역에서 근거가 빠졌나요?</h3><p className="note">최대 500개 질문의 저장된 실행만 살펴봐요. 정답이나 단계 기록이 없는 질문은 단정하지 않아요.</p>
      {data?.losses.map(loss=><div className="loss-line" key={loss.stage}><p><strong>{loss.count}개 질문</strong>이 <Term name={loss.stage}/> 단계에서 정답 근거를 놓쳤어요.</p><ul>{loss.questions.slice(0,5).map((row,i)=><li key={i}><a href={`/traces?trace=${row.trace_id}`}>{row.question}</a></li>)}</ul>{loss.questions.length>5 && <p className="small faint">외 {loss.questions.length-5}개</p>}</div>)}
      {data && !data.losses.length && <p>확인한 기록에서는 빠진 역을 찾지 못했어요. 미판정 {data.unjudged}개는 정답과 단계 기록을 먼저 확인해 주세요.</p>}
    </div>
    {(experiment.error || data?.suggestions?.length>0) && <div className="experiment-next">{experiment.error && <FriendlyError error={experiment.error}/>}<h3>다음에 확인해 볼 것</h3>{data?.suggestions?.map(item=><Button key={item.label} onClick={()=>onSuggest?.(item)}>{item.label}</Button>)}</div>}
    <LoadState loading={request.loading} error={request.error} retry={request.reload}>품질과 비용, 근거 경로를 살펴보고 있어요.</LoadState>
  </section>;
}
