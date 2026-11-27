import {useCallback,useEffect,useRef,useState} from 'react';

/** Keep IME composition local; publish the completed query after a short quiet period. */
export function useSearchQuery(initialValue='',delay=220){
 const [input,setInput]=useState(initialValue),[query,setQuery]=useState(initialValue),[composing,setComposing]=useState(false);
 const timer=useRef(null),composingRef=useRef(false),latest=useRef(input);latest.current=input;
 const cancel=useCallback(()=>{clearTimeout(timer.current);timer.current=null;},[]);
 const clear=useCallback(()=>{cancel();composingRef.current=false;setComposing(false);setInput('');setQuery('');},[cancel]);
 const flush=useCallback(()=>{if(composingRef.current)return;cancel();setQuery(latest.current);},[cancel]);
 useEffect(()=>{cancel();if(!composing)timer.current=setTimeout(()=>setQuery(input),delay);return cancel;},[input,composing,delay,cancel]);
 const bind={value:input,onChange:e=>{const next=e.target.value;latest.current=next;if(next===''&&!composingRef.current)clear();else setInput(next);},onCompositionStart:()=>{cancel();composingRef.current=true;setComposing(true);},onCompositionEnd:e=>{latest.current=e.currentTarget.value;setInput(e.currentTarget.value);composingRef.current=false;setComposing(false);},onKeyDown:e=>{if(e.key==='Enter'&&!e.isComposing&&!e.nativeEvent?.isComposing&&e.keyCode!==229)flush();}};
 return {input,query,bind,clear,flush,setInput};
}
