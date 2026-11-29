import { fieldLabel, operatorLabel, pipelineLabels } from "./labels.js";

// Ordered, recorded fields to show on a card. Defaults and field help come from the operator registry.
const highlights = {
  "parse.manual":["base_parser","missing_pages"], "chunk.manual":["size","oversize","content_ref.chars"], document_v1:["scope_policy"],
  split_sections:["depth"], structured:["size","oversize"], recursive:["size","overlap"], fixed:["size","overlap"],
  split_regex:["pattern"], sentences:["size","overlap"], merge_scoped:["min_size","max_size"], merge_small:["min_size","max_size"],
  overlap_next:["chars"], group_evidence:["max_chars","include_tables"], preserve_tables:["max_size"],
  text:["section_path","max_chars"], lead:["chars","section_path"], title:["path_tail"], llm_summary:["model","max_input_chars"],
  normalize:["lowercase"], regex_replace:["replace"], dense:["top_k","weight"], bm25:["top_k","weight","tokenizer"],
  rrf:["k"], weighted:["normalize"], mmr:["lambda_","top_k"], min_score:["min_score"], limit:["top_k"],
  expand_parent:["level"], expand_neighbors:["window","max_chars"], expand_section:["depth","max_chars"],
  expand_evidence_groups:["max_groups","max_extra_chars"], rerank:["model","top_k"], rerank_rrf:["model","top_k","rerank_weight"],
  link_expand:["keep","max_add"], proc_link:["keep","max_add"], clause_coverage:["max_promotions","min_coverage"],
  budget:["top_k","max_tokens"], manual_qa:["version"], document_qa:["version","language"],
  parse:["base_parser","extract_tables"], embed:["model","dim"], generate:["model","max_output_tokens"],
  context:["top_k","max_chars"], validate:["check_pages","check_models"], cache:["enabled"], query_embedding:["prefix","suffix"],
  run:["mode"], index:["name","level"], retrieval:["top_k","scope","use_model_filter"],
};
const shortLabels = {top_k:"후보", weight:"가중치", scope_policy:"범위 정책", k:"결합 상수", size:"청크", overlap:"겹침", lambda_:"관련도 비중", max_output_tokens:"출력 한도",
  max_tokens:"예산", min_size:"최소", max_size:"최대", base_parser:"파서", replace:"치환", min_score:"하한",
  level:"계층", name:"이름", normalize:"정규화", version:"버전", content_ref:"원문 참조", within:"상위 계층", mode:"실행 모드",
  use_model_filter:"모델 필터", dim:"차원", keep:"유지 개수", max_add:"최대 추가", prefix:"접두어", suffix:"접미어"};
const structuralKeys = new Set(["parse","chunking","indexes","query","query_embedding","retrieval","post","context","prompt","generation","validation","cache"]);
const entries = obj => obj && typeof obj==="object" ? Object.entries(obj) : [];
const under = (path, root) => path===root || path.startsWith(root+".");
const join = (base, key) => base ? base+"."+key : key;
const named = value => entries(value).filter(([,item])=>item && typeof item==="object").map(([key, item])=>[item?.name ?? key,item]);
const fullKey = n => n.op ? n.slot+"."+n.op : n.slot;

export function literal(value) {
  if (value===undefined) return "설정 없음";
  if (value===null) return "없음";
  if (typeof value==="boolean") return value ? "예" : "아니오";
  if (typeof value==="number") return value.toLocaleString("ko", { maximumFractionDigits: 5 });
  if (typeof value==="string") return value==="" ? "빈 문자열" : value;
  if (Array.isArray(value) && value.every(v => v===null || typeof v!=="object")) return value.length ? value.map(literal).join(", ") : "없음";
  return JSON.stringify(value);
}

function fields(data, base, schema, except=[]) {
  function expand(key, value, path) {
    if (value && !Array.isArray(value) && typeof value==="object" && Object.keys(value).length) {
      return entries(value).flatMap(([child,v])=>expand(join(key,child),v,join(path,child)));
    }
    return [{key,value,path,schema}];
  }
  return entries(data).filter(([key])=>!except.includes(key)).flatMap(([key,value])=>expand(key,value,join(base,key)));
}

export function buildNodes(config) {
  const nodes=[];
  function node(slot, path, step, group, options={}) {
    const op=step?.op, schema=op ? slot+"."+op : slot;
    const data=step && Object.hasOwn(step,"params") ? step.params : step;
    const fieldPath=step && Object.hasOwn(step,"params") ? path+".params" : path;
    const params=fields(data,fieldPath,schema,["op"]);
    if (fieldPath!==path) params.push(...fields(step,path,schema,["params","op"]));
    const n={slot, path, op, group, key:path+"/"+(op || ""), fields:params, ...options};
    nodes.push(n);
    return n;
  }
  function sequence(slot, path, list, group, options={}) {
    const seen=new Map();
    return (Array.isArray(list)?list:[]).map((s,i)=>{
      const op=s?.op || "", nth=seen.get(op) || 0;
      seen.set(op,nth+1);
      return node(slot,join(path,i+":"+op),s,group,{...options,key:path+"/"+op+"#"+nth,position:i});
    });
  }
  function attach(list, extra, slot, path, group, options={}) {
    if (!extra.length) return;
    const first=list[0] || node(slot,path,null,group,options);
    first.fields.push(...extra);
  }
  if (config?.parse) node("parse","parse",config.parse,"parse");
  const chunking=config?.chunking;
  if (chunking) {
    const first=nodes.length;
    if (chunking.stream) node("stream","chunking.stream",chunking.stream,"stream");
    for (const [name,level] of named(chunking.levels)) {
      const base="chunking.levels."+name, group="chunk/"+name;
      const options={scope:name};
      const list=sequence("chunk",base+".steps",level.steps,group,options);
      attach(list,fields(level,base,"level",["steps"]),"chunk",base,group,options);
    }
    attach(nodes.slice(first),fields(chunking,"chunking","chunking",["levels","stream"]),"chunk","chunking","chunk");
  }
  for (const [name,index] of named(config?.indexes)) {
    const path="indexes."+name, group="index/"+name, options={scope:name};
    if (index.represent) node("represent",path+".represent",index.represent,group,options);
    if (index.embedder) node("embed",path+".embedder",index.embedder,group,options);
    node("index",path,null,group,{...options,fields:fields(index,path,"index",["represent","embedder"])});
  }
  sequence("query","query",config?.query,"query");
  if (config?.query_embedding) node("query_embedding","query_embedding",config.query_embedding,"query_embedding");
  for (const [name,stage] of named(config?.retrieval)) {
    const path="retrieval."+name, group="retrieve/"+name, options={scope:name};
    sequence("retrieve",path+".retrievers",stage.retrievers,group,options);
    if (stage.fuse) node("fuse",path+".fuse",stage.fuse,"fuse/"+name,options);
    node("retrieval",path,null,(stage.fuse?"fuse/":"retrieval/")+name,{
      ...options,fields:fields(stage,path,"retrieval",["retrievers","fuse"]),
    });
  }
  sequence("post","post",config?.post,"post");
  for (const [key,slot] of [["context","context"],["prompt","prompt"],["generation","generate"]]) {
    if (config?.[key]) node(slot,key,config[key],slot);
  }
  sequence("validate","validation",config?.validation,"validate");
  if (config?.cache) node("cache","cache",config.cache,"cache");
  const rest=Object.fromEntries(entries(config).filter(([key])=>!structuralKeys.has(key)));
  if (Object.keys(rest).length) node("run","",rest,"run",{key:"run",path:"run"});
  // Several configured search stages can invoke the same operator and index.
  const occurrences=new Map();
  for (const n of nodes.filter(n=>["retrieve","fuse","post","validate"].includes(n.slot))) {
    const index=n.fields.find(f=>f.key==="index")?.value || "";
    const key=fullKey(n)+"/"+index;
    n.traceIndex=occurrences.get(key) || 0;
    occurrences.set(key,n.traceIndex+1);
  }
  return nodes;
}

const stable = value => JSON.stringify(value, (_,v)=> v && typeof v==="object" && !Array.isArray(v)
  ? Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])) : v);
export const sameValue = (a,b) => stable(a)===stable(b);
export const fieldId = field => field.schema+"."+field.key;

// The comparison API owns the set of changes. A collapsed list change is attached only
// to members added, removed, reordered, or edited inside that list.
export function pipelineNodes(config, previous, diff={}) {
  const current=buildNodes(config);
  if (!previous) return current;
  const prior=buildNodes(previous), byKey=new Map(prior.map(n=>[n.key,n]));
  const paths=Object.keys(diff), all=current.map(n=>({...n, before:byKey.get(n.key)}));
  const keys=new Set(current.map(n=>n.key));
  for (const old of prior) if (!keys.has(old.key)) all.push({...old,path:"removed/"+old.path,before:old,removed:true});
  for (const n of all) {
    const old=n.before, path=n.removed ? old.path : n.path;
    const matches=paths.filter(p=>under(path,p) || under(p,path) || n.fields.some(f=>under(p,f.path) || under(f.path,p)));
    if (!matches.length) continue;
    if (n.removed) n.status="삭제";
    else if (!old) n.status="추가";
    else {
      const beforeFields=new Map(old.fields.map(f=>[fieldId(f),f.value]));
      for (const p of matches) {
        const [a,b]=diff[p];
        if (!Array.isArray(a) || !Array.isArray(b) || !under(path,p) || !under(old.path,p)) continue;
        const position=(node,list)=>{
          const child=node.path.slice(p.length+1).split(".")[0], step=child.match(/^(\d+):/);
          return step ? Number(step[1]) : list.indexOf(child);
        };
        const from=position(old,a), to=position(n,b);
        if (from>=0 && to>=0 && from!==to) n.orderChange=[from+1,to+1];
      }
      if (n.orderChange || n.fields.length!==old.fields.length || n.fields.some(f=>!sameValue(f.value,beforeFields.get(fieldId(f))))) n.status="변경";
    }
    if (n.status) n.changes=matches;
  }
  return all;
}

export function nodeName(node, registry) {
  return node.op ? operatorLabel(node.slot,node.op,registry) : pipelineLabels[node.slot] || fieldLabel(node.slot);
}
export function coreFields(n) {
  const keys=highlights[fullKey(n)] || highlights[n.op] || highlights[n.slot] || [];
  return keys.flatMap(key=>{
    const field=n.fields.find(f=>f.key===key);
    return field ? [field] : [];
  });
}
export function fieldName(f, registry) {
  const title=registry?.[f.schema]?.fields?.[f.key]?.title;
  return title && /[가-힣]/.test(title) ? title : f.key.split(".").map(k=>shortLabels[k] || fieldLabel(k)).join(" · ");
}
export function fieldUnit(f,n) {
  if (["size","overlap","min_size","max_size"].includes(f.key)) {
    const unit=n.fields.find(p=>p.key==="unit")?.value;
    return {chars:"자",tokens:"토큰"}[unit] || unit || "";
  }
  if (f.key.endsWith("_tokens")) return "토큰";
  if (f.key.endsWith("_chars") || f.key==="chars") return "자";
  return "";
}
export function summaryText(f,n,registry) {
  const value=f.value;
  if (value==null || value==="") return "";
  const label=shortLabels[f.key] || fieldName(f,registry);
  return (f.key==="model"?"":label+" ")+literal(value)+fieldUnit(f,n);
}

const offlineStages={parse:"pdf_parsing",stream:"chunking",chunk:"chunking",index:"vector_indexing",represent:"index_text",embed:"embedding",query:"query_processing",query_embedding:"query_embedding"};
export function nodeEvidence(n,links=[],stages=[]) {
  if (n.removed) return {};
  const offline=offlineStages[n.slot];
  const index=n.slot==="retrieve" ? n.fields.find(f=>f.key==="index")?.value :
    ["index","represent","embed"].includes(n.slot) ? n.scope : null;
  const traceName={retrieve:n.op+"_retrieval",fuse:n.op+"_fusion",post:n.op,context:"context_assembly",
    prompt:"prompt_construction",generate:"llm_generation",validate:n.op==="citations" && "citation_validation"}[n.slot];
  const candidates=links.filter(l=>(offline ? l.stage===offline : l.operator ? l.operator===fullKey(n) : l.stage===traceName) &&
    (!l.index || !index || l.index===index));
  const link=candidates[n.traceIndex || 0];
  const traceKey=link?.trace_key;
  const stage=stages.find(s=>s.key===traceKey) || stages.filter(s=>
    (n.slot==="retrieve" && s.kind==="retrieve" && s.key===n.op) ||
    (n.slot==="context" && s.key==="context_assembly") ||
    (n.slot==="validate" && n.op==="citations" && s.key==="citation_validation"))[n.traceIndex || 0];
  return {link, stage};
}

// Stage rows may hold a single operator, a whole chunking policy, or a recorded query sequence.
export function traceNodes(row) {
  const value=row.config;
  if (!value) return [];
  if (value.parse || value.indexes || value.chunking) return buildNodes(value);
  if (value.levels) return buildNodes({chunking:value});
  if (Array.isArray(value.steps)) return buildNodes({query:value.steps});
  const slot=row.operator?.split(".")[0] || {pdf_parsing:"parse",index_text:"represent",embedding:"embed",vector_indexing:"index"}[row.stage] || "run";
  const path=row.stage || row.operator || "run", schema=value.op ? slot+"."+value.op : slot;
  return [{slot,path,key:path,op:value.op,fields:fields(value.params ?? value,path,schema,["op"])}];
}
