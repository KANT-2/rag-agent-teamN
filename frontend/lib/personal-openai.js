import {session,sessionIdentity} from './api.js';
import {href} from './router.js';

export function safeReturnPath(value){
 if(typeof value!=='string'||value.length>2048||!value.startsWith('/records?')||/[\u0000-\u001f\u007f]/.test(value))return '';
 try{
  const url=new URL(value,location.origin),params=url.searchParams;
  if(url.origin!==location.origin||url.pathname!=='/records'||url.hash||[...params.keys()].some(key=>!['id','tab','purpose','return_record'].includes(key))||params.getAll('id').length!==1||['tab','purpose','return_record'].some(key=>params.getAll(key).length>1))return '';
  if(!/^(?:[a-f0-9]{64}|rec_\d{8}T\d{6}_[a-f0-9]{8})$/.test(params.get('id')||''))return '';
  if(params.has('tab')&&!['overview','documents','chunks','vectors','questions','stages','reports','reproduction'].includes(params.get('tab')))return '';
  if(params.has('purpose')&&params.get('purpose')!=='submission')return '';
  if(params.has('return_record')&&(params.get('purpose')!=='submission'||!/^(?:[a-f0-9]{64}|rec_\d{8}T\d{6}_[a-f0-9]{8})$/.test(params.get('return_record'))))return '';
  return url.pathname+url.search;
 }catch{return '';}
}
export const personalKeySettingsHref=returnTo=>href('settings',{section:'openai',return_to:safeReturnPath(returnTo)});
export const savedPersonalKeyHeaders=()=>session.get().google_user&&session.get().personal_openai?{'X-Use-Saved-OpenAI-Key':'1'}:undefined;
export function updatePersonalKeyStatus(configured,identity){
 session.set(current=>sessionIdentity(current.google_user)===identity?{...current,personal_openai:Boolean(configured)}:current);
}
