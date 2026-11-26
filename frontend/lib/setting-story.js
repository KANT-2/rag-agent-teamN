import { OPTION_COPY } from './option-copy.js';
export function flattenSettings(value,path='',out={}) {
  if(value && typeof value==='object') for(const [key,part] of Object.entries(value))flattenSettings(part,path?`${path}.${key}`:key,out);
  else out[path]=value;
  return out;
}
export function settingChanges(current,changed) {
  const a=flattenSettings(current || {}),b=flattenSettings(changed || {});
  return [...new Set([...Object.keys(a),...Object.keys(b)])].filter(key=>JSON.stringify(a[key])!==JSON.stringify(b[key])).map(key=>({path:key,key:key.split('.').at(-1),a:a[key],b:b[key]}));
}
export function settingChangeStory(current,changed,{preview=false}={}) {
  const diff=settingChanges(current,changed),first=diff.find(item=>OPTION_COPY[item.key]) || diff[0];
  if(!first)return preview?'아직 바꾼 설정이 없어요. 옵션을 바꾸면 여기서 전후를 보여 드려요.':'기본 설정을 그대로 써요. 옵션 하나를 바꿔 같은 문서에서 비교해 보세요.';
  const name=OPTION_COPY[first.key]?.[0] || (first.key==='op'?'처리 방식':'설정');
  const show=value=>value==null?'기본값':typeof value==='boolean'?value?'켬':'끔':String(value).slice(0,50);
  return `${name} ${show(first.a)} → ${show(first.b)}. ${OPTION_COPY[first.key]?.[1] || '아래에서 같은 문서의 차이를 확인해 보세요.'}${diff.length>1?' 여러 옵션을 바꾸면 무엇 때문에 달라졌는지 알기 어려워요.':''}`;
}
