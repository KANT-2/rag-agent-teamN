import { useState } from 'react';
import { api } from '../lib/api.js';
import { useAsync } from '../lib/hooks.js';
import { creatorLabel,fmtTime } from '../lib/format.js';
import { plain } from '../lib/glossary.js';
import { OPTION_COPY } from '../lib/option-copy.js';
import { Modal } from './Modal.jsx';
import { Field,Select } from './form.jsx';
import { Button,LoadState } from './ui.jsx';
const path=stage=>stage==='retrieval'?'search':stage;
const show=value=>value==null?'기본값':typeof value==='object'?JSON.stringify(value).slice(0,70):String(value);
export function ChangeLines({changes=[]}) {
  return changes.length?<ul className="setting-change-lines">{changes.slice(0,12).map((item,i)=><li key={i}>{OPTION_COPY[item.key || item.path.split('.').at(-1)]?.[0] || (item.key==='op'?'처리 방식':'설정')}: {show(item.a)} → {show(item.b)}</li>)}</ul>:<p>팀 기본값을 그대로 썼어요.</p>;
}
export function VersionStory({stage,record,expanded=false}) {
  const [open,setOpen]=useState(expanded),[compare,setCompare]=useState(false),[previous,setPrevious]=useState('');
  const id=record?.record_id,kind=record?.kind;
  const data=useAsync(signal=>api('/learning/journey',{signal,query:{stage,kind,record_id:id}}),[stage,kind,id],{enabled:open && Boolean(id),keep:false});
  const catalog=useAsync(signal=>api(`/data/versions/${path(stage)}`,{signal,query:{status:'done',limit:100}}),[stage],{enabled:compare});
  const choices=(catalog.data?.records || []).filter(item=>item.record_id!==id);
  const selected=choices.find(item=>`${item.kind}:${item.record_id}`===previous) || choices[0];
  const pair=useAsync(signal=>api('/learning/journey/compare',{signal,query:{stage,kind,record_id:id,previous_kind:selected.kind,previous_id:selected.record_id}}),[stage,kind,id,selected?.kind,selected?.record_id],{enabled:compare && Boolean(selected),keep:false});
  const current=data.data?.current;
  return <><details className="version-story" open={open} onToggle={event=>setOpen(event.currentTarget.open)}><summary>만든 과정과 설정 차이</summary><div className="version-story-body">
    {record.alias && <details className="version-alias-details"><summary>결과 이름 자세히</summary><code>{record.alias}</code></details>}
    <LoadState loading={data.loading} error={data.error} retry={data.reload}>만든 과정을 확인하고 있어요.</LoadState>
    {current && <><p>{creatorLabel(current)} · {fmtTime(current.created_at)}</p><p>사용 문서: {data.data.documents.join(', ') || '원본 문서 정보를 확인해 주세요.'}</p><p>확인하고 싶은 것: {current.purpose || '목적을 적지 않았어요.'}</p><h4>{data.data.comparison_basis || "입력 결과"}과 바꾼 설정</h4><ChangeLines changes={data.data.changes}/>
      <ol className="version-lineage">{data.data.lineage.map(node=><li key={`${node.stage}:${node.kind}:${node.record_id}`}><a href={`/${node.stage}?kind=${encodeURIComponent(node.kind)}&version=${encodeURIComponent(node.record_id)}`}>{plain(node.stage)} · {node.documents[0] || '입력 문서'}</a><small> · {creatorLabel(node)}</small></li>)}</ol>
    </>}
    <Button onClick={()=>setCompare(true)}>이전 결과와 비교</Button>
  </div></details>
  {compare && <Modal open title="이전 결과와 비교" onClose={()=>setCompare(false)}><Field label="비교할 이전 결과"><Select value={selected?`${selected.kind}:${selected.record_id}`:''} onChange={event=>setPrevious(event.target.value)}>{choices.map(item=><option key={`${item.kind}:${item.record_id}`} value={`${item.kind}:${item.record_id}`}>{item.filename?.split(',')[0] || '준비한 문서'} · {creatorLabel(item)} · {fmtTime(item.created_at)}</option>)}</Select></Field>
    <LoadState loading={pair.loading || catalog.loading} error={pair.error || catalog.error} retry={()=>{catalog.reload();pair.reload();}}>두 결과를 비교하고 있어요.</LoadState>
    {!choices.length && catalog.data && <p>같은 단계의 결과를 하나 더 만들면 여기서 비교할 수 있어요.</p>}
    {pair.data && <><h3>이전 결과 → 지금 결과</h3><ChangeLines changes={pair.data.changes}/>{Object.entries(pair.data.deltas).filter(([key])=>['pages','chunks','vectors','dimension'].includes(key)).map(([key,value])=><p key={key}>{({pages:'문서 쪽',chunks:'나눈 조각',vectors:'검색용 조각',dimension:'조각마다 적은 숫자'})[key]} {pair.data.previous.counts[key]} → {pair.data.current.counts[key]} ({value>0?'+':''}{value})</p>)}</>}
  </Modal>}
  </>;
}
