/** 검색은 한글 조합이 끝난 뒤 300ms에 한 번만 보내요. 주소에는 확정한 검색어만 남겨요. */
import { useEffect, useRef, useState } from 'react';
import { setRouteParams, useScreenParams } from './router.js';
export function useSearchQuery({ active=true, syncURL=true }={}) {
  const params=useScreenParams(active), address=syncURL ? params.get('q') || '' : '';
  const [value,setValue]=useState(address), [query,setQuery]=useState(address), [composing,setComposing]=useState(false);
  const lastAddress=useRef(address), timer=useRef(null);
  useEffect(()=>{
    if(address!==lastAddress.current){lastAddress.current=address;setValue(address);setQuery(address);}
  },[address]);
  function commit(text=value){
    clearTimeout(timer.current);
    if(composing || !active)return;
    const next=text.trim();setQuery(next);
    if(syncURL){lastAddress.current=next;setRouteParams({q:next});}
  }
  useEffect(()=>{
    if(!active || composing)return undefined;
    timer.current=setTimeout(()=>commit(value),300);
    return ()=>clearTimeout(timer.current);
  },[value,composing,active]);
  const inputProps={value,onChange:event=>setValue(event.target.value),
    onCompositionStart:()=>{clearTimeout(timer.current);setComposing(true);},
    onCompositionEnd:event=>{setValue(event.currentTarget.value);setComposing(false);},
    onKeyDown:event=>{if(event.key==='Enter'){if(event.nativeEvent.isComposing || composing)return;event.preventDefault();commit();}}};
  return {value,query,setValue,inputProps,commit,clear:()=>{setValue('');commit('');}};
}
