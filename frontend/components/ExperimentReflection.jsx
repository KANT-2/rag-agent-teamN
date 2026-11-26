import { useEffect,useState } from 'react';
import { api, useSession } from '../lib/api.js';
import { useAction,useAsync } from '../lib/hooks.js';
import { experimentNotes } from '../lib/resources.js';
import { Field,Select,TextArea } from './form.jsx';
import { Button,LoadState,Status } from './ui.jsx';
export function ExperimentReflection({experiment,version,onSaved,onSettled,request}) {
  const session=useSession();
  const ownRequest=useAsync(signal=>api(`/experiments/${experiment.experiment_id}/note`,{signal}),[experiment.experiment_id,version],{enabled:!request,keep:false});
  const note=request || ownRequest;
  useEffect(()=>{onSettled?.(Boolean(note.data?.experiment?.experiment_id===experiment.experiment_id || note.error));},[note.data,note.error,experiment.experiment_id,onSettled]);
  const [decision,setDecision]=useState(''),[verdict,setVerdict]=useState(''),[memo,setMemo]=useState(''),[dirty,setDirty]=useState(false);
  useEffect(()=>{if(note.data && !dirty){const content=note.data.note?.content || {};setDecision(content.decision || '');setVerdict(content.verdict || '');setMemo(content.decision_rationale || '');}},[note.data,dirty]);
  const [save,saving]=useAction(async()=>{
    await api(`/experiments/${experiment.experiment_id}/note`,{method:'PUT',body:{...(note.data.note?.content || {}),decision,verdict,decision_rationale:memo,base_revision:note.data.note?.revision || 0,request_id:crypto.randomUUID(),author:session.profile?.account || session.google_user?.email || 'local'}});
    setDirty(false);experimentNotes.reload();note.reload();onSaved?.();return true;
  });
  return <section className="experiment-reflection journey-card line-compare" aria-label="가설과 내 판단">
    <h2>내 가설과 결과를 함께 봐요</h2><p className="reflection-hypothesis"><strong>가설</strong> · {experiment.hypothesis || note.data?.note?.content?.hypothesis || '가설을 적지 않았어요. 실제 결과를 보고 다음 생각을 적어 보세요.'}</p>
    <p className="note">점수가 올라도 가설이 맞았는지는 직접 판단해 주세요. 위 판정 카드의 품질과 비용을 함께 살펴봐요.</p>
    <div className="reflection-fields"><Field label="가설에 대한 내 판단"><Select value={verdict} onChange={event=>{setVerdict(event.target.value);setDirty(true);}}><option value="">고르세요</option><option value="success">맞았어요</option><option value="partial">일부 맞았어요</option><option value="failure">아니었어요</option><option value="inconclusive">아직 몰라요</option></Select></Field>
    <Field label="이 설정은 어떻게 할까요?"><Select value={decision} onChange={event=>{setDecision(event.target.value);setDirty(true);}}><option value="">고르세요</option><option value="adopt">채택</option><option value="hold">보류</option><option value="reject">버림</option></Select></Field></div>
    <Field label="판단 메모"><TextArea rows={2} value={memo} maxLength={20000} onChange={event=>{setMemo(event.target.value);setDirty(true);}} placeholder="예: 5개 더 찾았지만 비용이 커서 우선 보류해요."/></Field>
    <div className="actions"><Button className="btn btn-primary" busy={saving.busy} disabled={!note.data || !dirty} onClick={save}>내 판단 저장</Button><Button className="btn btn-quiet" onClick={note.reload}>최신 기록 확인</Button></div>
    <Status error={saving.error}>{saving.result!==undefined?'판단을 저장했어요.':''}</Status><LoadState error={note.error} retry={note.reload}/>
  </section>;
}
export function ExperimentTree({records,all}) {
  const depth=item=>{let value=0,parent=item.parent_experiment_id;const seen=new Set([item.experiment_id]);while(parent && value<8 && !seen.has(parent)){seen.add(parent);value++;parent=all.find(row=>row.experiment_id===parent)?.parent_experiment_id;}return value;};
  return <ol className="experiment-tree" aria-label="실험 계보">{records.map(item=><li key={item.experiment_id} style={{paddingInlineStart:`${Math.min(depth(item),4)*12+8}px`}}><a href={`/experiments?exp=${item.experiment_id}`}>{depth(item)?'↳ ':''}{item.name}</a><small>{item.hypothesis || item.purpose || '앞 실험에서 이어 생각해요.'}</small></li>)}</ol>;
}
