import { useEffect, useState } from "react";
import { useConfirm } from "./feedback.jsx";
import { Field, TextInput } from "./form.jsx";
import { Button, Status } from "./ui.jsx";
import { api } from "../lib/api.js";
import { useAction, useAsync } from "../lib/hooks.js";

const dateLabel=value=>value?new Date(value).toLocaleDateString('ko-KR',{month:'2-digit',day:'2-digit'}):'확인 중';

/** 개인 API 키(rlab_…) 발급. 에이전트의 `python -m lab` 이 기록을 올리고 조회할 때 쓴다. */
export function PersonalApiKeySettings({active=true}) {
  const saved=useAsync(signal=>api('/api-key',{signal}),[],{enabled:active});
  const confirm=useConfirm(),[secret,setSecret]=useState('');
  const [issue,issuing]=useAction(async()=>{
    if(saved.data?.exists && !await confirm({title:'개인 키 다시 발급',message:'기존 키를 쓰던 에이전트 환경은 새 키로 바꿔야 해요.',ok:'새 키 발급'}))return;
    const result=await api('/api-key',{method:'POST'});setSecret(result.key);saved.reload();
  });
  const [copy,copying]=useAction(async()=>{await navigator.clipboard.writeText(secret);return '개인 키를 복사했어요.';});
  useEffect(()=>{if(!active)setSecret('');else if(location.hash==='#personal-api-key')document.getElementById('personal-api-key')?.scrollIntoView({block:'start'});},[active]);
  return <section className="block personal-api-key" id="personal-api-key" aria-labelledby="personal-api-key-title"><h2 id="personal-api-key-title">개인 API 키</h2>
    <p className="note">에이전트가 <code>python -m lab</code>으로 기록을 올리고 조회할 때 쓰는 출입증이에요. <code>RAG_LAB_API_KEY</code> 환경변수에 넣어요.</p>
    <p className="personal-key-status">{saved.loading?'키 상태를 확인하고 있어요.':saved.data?.exists?`발급된 키가 있어요  ${saved.data.expired?'만료됐어요':'만료 '+dateLabel(saved.data.expires_at)}`:'아직 발급한 개인 키가 없어요.'}</p>
    <Button className="btn" disabled={saved.loading || Boolean(saved.error)} busy={issuing.busy} onClick={issue}>{saved.data?.exists?'개인 키 다시 발급':'개인 키 발급'}</Button>
    {secret && <div className="form-stack"><p>지금 한 번만 확인할 수 있어요. 필요한 곳에 붙여 넣어 주세요.</p><Field label="새 개인 API 키"><TextInput type="password" readOnly value={secret} autoComplete="off"/></Field><div className="actions"><Button onClick={copy}>개인 키 복사</Button><Button onClick={()=>setSecret('')}>키 표시 닫기</Button></div></div>}
    <Status error={saved.error || issuing.error || copying.error}>{copying.result}</Status>
  </section>;
}
