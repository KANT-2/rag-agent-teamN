/** A bounded, session-local cache for read requests. Every consumer receives its own value. */
const values=new Map(),pending=new Map(),signalKeys=new WeakMap();
let generation=0;
const MAX_ENTRIES=96;
const clone=value=>value==null?value:structuredClone(value);
const aborted=()=>new DOMException('요청이 취소되었습니다.','AbortError');
export function canonicalRequestKey(url){const [path,query='']=url.split('?');const params=new URLSearchParams(query);params.sort();return path+(params.size?'?'+params.toString():'');}
export function clearRequestCache(){generation++;values.clear();pending.clear();}
export function invalidateRequestKey(key){values.delete(key);pending.delete(key);}
export function invalidateSignalRequests(signal){for(const key of signalKeys.get(signal)||[])invalidateRequestKey(key);}
function remember(signal,key){if(!signal)return;const keys=signalKeys.get(signal)||new Set();keys.add(key);signalKeys.set(signal,keys);}
export function readRequest(key,load,{signal,ttl=0}={}){
 if(signal?.aborted)return Promise.reject(aborted());
 if(!ttl)return load(signal);
 remember(signal,key);
 const saved=values.get(key);
 if(saved&&saved.expires>Date.now()){values.delete(key);values.set(key,saved);return Promise.resolve(clone(saved.value));}
 if(saved)values.delete(key);
 let entry=pending.get(key);
 if(!entry||entry.controller.signal.aborted){
  const epoch=generation,controller=new AbortController();entry={controller,users:new Set(),settled:false};pending.set(key,entry);
  entry.promise=Promise.resolve().then(()=>load(controller.signal)).then(value=>{
   if(!controller.signal.aborted&&generation===epoch&&pending.get(key)===entry){values.delete(key);values.set(key,{value,expires:Date.now()+ttl});while(values.size>MAX_ENTRIES)values.delete(values.keys().next().value);}
   return value;
  }).finally(()=>{entry.settled=true;if(pending.get(key)===entry)pending.delete(key);});
 }
 return new Promise((resolve,reject)=>{
  const token={};entry.users.add(token);let finished=false;
  const cleanup=()=>{entry.users.delete(token);signal?.removeEventListener('abort',cancel);};
  const cancel=()=>{if(finished)return;finished=true;cleanup();reject(aborted());if(!entry.users.size&&!entry.settled){entry.controller.abort();if(pending.get(key)===entry)pending.delete(key);}};
  signal?.addEventListener('abort',cancel,{once:true});
  entry.promise.then(value=>{if(finished)return;finished=true;cleanup();resolve(clone(value));},error=>{if(finished)return;finished=true;cleanup();reject(error);});
 });
}
