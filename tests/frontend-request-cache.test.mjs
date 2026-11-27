import test from 'node:test';
import assert from 'node:assert/strict';
import {readRequest,clearRequestCache,invalidateSignalRequests,canonicalRequestKey} from '../frontend/lib/request-cache.js';
import {api,session,sessionIdentity} from '../frontend/lib/api.js';
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return{promise,resolve,reject};};

test('identical reads share a request while cancellation and returned objects remain independent',async()=>{
 clearRequestCache();let calls=0;const source=deferred(),first=new AbortController(),second=new AbortController();
 const load=()=>{calls++;return source.promise;};
 const a=readRequest('shared',load,{signal:first.signal,ttl:1000});
 const b=readRequest('shared',load,{signal:second.signal,ttl:1000});
 const cancelled=assert.rejects(a,{name:'AbortError'});first.abort();
 source.resolve({items:[{value:'original'}]});await cancelled;
 const result=await b;assert.equal(calls,1);result.items[0].value='edited in one consumer';
 assert.equal((await readRequest('shared',load,{ttl:1000})).items[0].value,'original');
});

test('the last cancellation stops the transport and a later read starts afresh',async()=>{
 clearRequestCache();let stopped=false,calls=0;const controller=new AbortController();
 const request=readRequest('cancel-all',signal=>new Promise((resolve,reject)=>{calls++;signal.addEventListener('abort',()=>{stopped=true;reject(new DOMException('cancelled','AbortError'));});}),{signal:controller.signal,ttl:1000});
 await Promise.resolve();const cancelled=assert.rejects(request,{name:'AbortError'});controller.abort();await cancelled;assert(stopped);
 assert.equal(await readRequest('cancel-all',()=>{calls++;return 'fresh';},{ttl:1000}),'fresh');assert.equal(calls,2);
});

test('a mutation invalidates both cached values and older requests that are still completing',async()=>{
 clearRequestCache();const older=deferred();
 const first=readRequest('version',()=>older.promise,{ttl:1000});await Promise.resolve();
 clearRequestCache();assert.equal(await readRequest('version',()=>Promise.resolve('after mutation'),{ttl:1000}),'after mutation');
 older.resolve('before mutation');assert.equal(await first,'before mutation');
 assert.equal(await readRequest('version',()=>Promise.resolve('should remain unused'),{ttl:1000}),'after mutation');
});

test('explicit reload only invalidates requests associated with that consumer',async()=>{
 clearRequestCache();const signal=new AbortController().signal;
 await readRequest('a',()=>Promise.resolve(1),{ttl:1000,signal});
 await readRequest('b',()=>Promise.resolve(2),{ttl:1000});
 invalidateSignalRequests(signal);
 assert.equal(await readRequest('a',()=>Promise.resolve(3),{ttl:1000}),3);
 assert.equal(await readRequest('b',()=>Promise.resolve(4),{ttl:1000}),2);
});

test('a slower shared read cannot overwrite the cache after explicit reload',async()=>{
 clearRequestCache();const older=deferred(),controller=new AbortController();
 const first=readRequest('reload-shared',()=>older.promise,{ttl:1000,signal:controller.signal});
 const other=readRequest('reload-shared',()=>Promise.resolve('unused'),{ttl:1000});
 await Promise.resolve();invalidateSignalRequests(controller.signal);
 assert.equal(await readRequest('reload-shared',()=>Promise.resolve('fresh'),{ttl:1000}),'fresh');
 older.resolve('old');assert.equal(await first,'old');assert.equal(await other,'old');
 assert.equal(await readRequest('reload-shared',()=>Promise.resolve('unused'),{ttl:1000}),'fresh');
});

test('expired and failed reads are fetched again, and query ordering shares the same cache key',async()=>{
 clearRequestCache();assert.equal(canonicalRequestKey('/api/replays?offset=0&q=abc'),canonicalRequestKey('/api/replays?q=abc&offset=0'));
 await readRequest('expires',()=>Promise.resolve(1),{ttl:1});await new Promise(resolve=>setTimeout(resolve,5));
 assert.equal(await readRequest('expires',()=>Promise.resolve(2),{ttl:1000}),2);
 await assert.rejects(readRequest('error',()=>Promise.reject(new Error('offline')),{ttl:1000}));
 assert.equal(await readRequest('error',()=>Promise.resolve('retried'),{ttl:1000}),'retried');
});

test('the real session email string scopes cached API results to the signed in account',async()=>{
 clearRequestCache();const originalFetch=globalThis.fetch;let calls=0;
 globalThis.fetch=async()=>{calls++;return new Response(JSON.stringify({account:session.get().google_user}),{headers:{'content-type':'application/json'}});};
 try{
  session.set({google_user:'alice@example.com'});
  assert.equal(sessionIdentity(session.get().google_user),'alice@example.com');
  assert.equal((await api('/replays',{query:{limit:20}})).account,'alice@example.com');
  session.set({google_user:'bob@example.com'});
  assert.equal((await api('/replays',{query:{limit:20}})).account,'bob@example.com');
  assert.equal(calls,2);
 }finally{globalThis.fetch=originalFetch;clearRequestCache();session.set({google_user:null});}
});
