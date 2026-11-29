import {useEffect,useRef,useState} from 'react';
import {api,apiUrl,session,sessionIdentity,useSession} from '../lib/api.js';
import {useAction,useAsync} from '../lib/hooks.js';
import {useScreenParams} from '../lib/router.js';
import {personalKeySettingsHref,safeReturnPath,updatePersonalKeyStatus} from '../lib/personal-openai.js';
import {Field,TextInput} from './form.jsx';
import { Button, Empty, LoadState, Panel, SectionHeading, Status, Tag } from "./ui.jsx";

export function PersonalOpenAISettings({active,returnTo:requestedReturnTo}){
 const sess=useSession(),identity=sessionIdentity(sess.google_user),signedIn=Boolean(sess.google_user),params=useScreenParams(active);
 const [key,setKey]=useState(''),[editing,setEditing]=useState(false),section=useRef(null),input=useRef(null);
 const status=useAsync(signal=>api('/personal-openai-key',{signal,fresh:true}),[identity],{enabled:active&&signedIn,keep:false});
 const configured=status.data?.configured??Boolean(sess.personal_openai),returnTo=safeReturnPath(requestedReturnTo||params.get('return_to'));
 useEffect(()=>{setKey('');setEditing(false);},[identity,active]);
 useEffect(()=>{if(active&&params.get('section')==='openai')requestAnimationFrame(()=>{section.current?.scrollIntoView({block:'start'});if(!configured)input.current?.focus({preventScroll:true});});},[active,params.get('section'),status.loading]);
 useEffect(()=>{if(status.data)updatePersonalKeyStatus(status.data.configured,identity);},[status.data,identity]);
 const [operation,setOperation]=useState('');
 const [mutate,mutation]=useAction(async kind=>{
  const owner=identity;setOperation(kind);
  try{
   if(kind==='save'){
    const result=await api('/personal-openai-key',{method:'PUT',body:{key:key.trim()}});
    if(sessionIdentity(session.get().google_user)!==owner)return;
    setKey('');setEditing(false);status.set(result);updatePersonalKeyStatus(result.configured,owner);
    return '내 OpenAI 키를 저장했습니다.';
   }
   await api('/personal-openai-key',{method:'DELETE',as:'none'});
   if(sessionIdentity(session.get().google_user)!==owner)return;
   setKey('');setEditing(false);status.set({configured:false});updatePersonalKeyStatus(false,owner);
   return '이 사이트에 저장한 내 OpenAI 키를 삭제했습니다.';
  }finally{setOperation('');}
 });
 const busy=mutation.busy;
 return <Panel stack ref={section} id="settings-personal-openai" className="personal-openai-settings" aria-labelledby="personal-openai-heading"><SectionHeading title="내 OpenAI API 키" id="personal-openai-heading" description="실험·재현에 사용할 내 키입니다. OpenAI 비용은 키를 발급한 계정에 청구됩니다.">{signedIn&&<Tag tone={configured ? "ok" : "neutral"}>{configured?'저장됨':'미등록'}</Tag>}</SectionHeading>
 {!signedIn?<Empty><p>{sess.google_enabled?'Google로 로그인한 뒤 내 키를 연결하세요.':'개인 키 연결은 Google 로그인 환경에서 사용할 수 있습니다.'}</p>{sess.google_enabled&&<Button href={apiUrl('/auth/google/login',{next:personalKeySettingsHref(returnTo)})}>Google로 로그인</Button>}</Empty>:<><LoadState loading={status.loading} error={status.error} retry={status.reload}>내 키의 저장 상태를 확인하는 중입니다.</LoadState>{configured&&!editing?<div className="personal-key-connected"><strong>저장한 내 키를 사용합니다.</strong><p>저장한 키 원문은 다시 표시하지 않습니다.</p><div className="actions"><Button busy={busy&&operation==='save'} disabled={busy} onClick={()=>{mutation.reset();setEditing(true);requestAnimationFrame(()=>input.current?.focus());}}>키 교체</Button><Button variant="danger" busy={busy&&operation==='remove'} disabled={busy} onClick={()=>mutate('remove')}>저장한 키 삭제</Button></div></div>:<form className="personal-key-form" onSubmit={event=>{event.preventDefault();if(key.trim()&&!busy)mutate('save');}}><Field label="개인 OpenAI API 키" note="키를 저장하면 입력란은 비워집니다."><TextInput ref={input} type="password" name="personal-openai-key" value={key} onChange={event=>setKey(event.target.value)} autoComplete="off" autoCapitalize="none" spellCheck={false} required disabled={busy} placeholder="OpenAI API 키"/></Field><div className="actions"><Button variant="primary" type="submit" busy={busy&&operation==='save'} disabled={busy||!key.trim()}>{configured?'새 키로 교체':'내 키 저장'}</Button>{configured&&<Button disabled={busy} onClick={()=>{mutation.reset();setKey('');setEditing(false);}}>취소</Button>}</div></form>}
 <Status error={mutation.error}>{!editing&&!busy?mutation.result:null}</Status>
 <p className="personal-key-note">교체·삭제 전에 접수된 작업은 기존 키로 계속 실행됩니다. 삭제는 이 사이트의 저장본에만 적용됩니다.</p>{configured&&returnTo&&<Button variant="primary" className="personal-key-return" href={returnTo}>재현 화면으로 돌아가기</Button>}
 </>}
 <p className="personal-key-note">제출·공식 채점 키는 제출 설정에서 별도로 관리합니다. 결과 보기·비교와 키가 필요 없는 검색·오프라인 작업에는 개인 키가 없어도 됩니다.</p></Panel>;
}

export function PersonalOpenAIUsage({required,returnTo}){
 const sess=useSession(),configured=Boolean(sess.google_user&&sess.personal_openai);
 if(required==null&&!configured)return null;
 return <div className={`personal-key-usage ${required&&!configured?'needs-key':''}`}><strong>{configured?'내 OpenAI 키 사용':required?'내 OpenAI 키 연결 필요':'키 없이 실행 가능'}</strong><p>{configured?'OpenAI 요청이 발생하면 저장한 내 키를 사용하며 비용은 해당 키의 계정에 청구됩니다.':required?'이 재현에는 OpenAI 요청이 필요합니다. 내 키를 저장한 뒤 돌아와 실행하세요.':'이 재현에는 OpenAI 키가 필요하지 않습니다.'}</p><a className="text-action" href={personalKeySettingsHref(returnTo)}>{configured?'내 키 관리':'내 키 연결'}</a></div>;
}
