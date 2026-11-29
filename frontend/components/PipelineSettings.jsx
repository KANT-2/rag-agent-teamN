import { useId, useMemo, useRef, useState } from "react";
import { api } from "../lib/api.js";
import { useAsync, useReplayContent } from "../lib/hooks.js";
import { fieldLabel, pipelineLabels } from "../lib/labels.js";
import { coreFields, fieldId, fieldName, fieldUnit, literal, nodeEvidence, nodeName, pipelineNodes, sameValue, summaryText, traceNodes } from "../lib/pipeline-settings.js";
import { filteredHref } from "../lib/question-filters.js";
import { recordTabHref, setRouteParams } from "../lib/router.js";
import { ConditionDiff } from "./ConditionDiff.jsx";
import { PromptDocuments } from "./PromptDocuments.jsx";
import { Button, Empty, LoadState, Panel, SectionHeading, TabBar, Tag } from "./ui.jsx";

const buildSlots=new Set(["parse","stream","chunk","represent","embed","index"]);
const auxiliary=new Set(["cache","run"]);
const laneOf=n=>buildSlots.has(n.slot)?"색인 구축":auxiliary.has(n.slot)?"부가 설정":"질문 처리";
const noNodes=[];
function useRegistry() {
  return useAsync(signal=>api("/replays/settings-schema",{signal}),[]);
}
function traceHref(id,link) {
  return id && link && recordTabHref(id,"stages",{stagePath:link.path,stageRow:link.row,stageView:"output",
    stageReading:"io",stageSearch:null,stageChunk:null,stageGroup:null,q:null});
}
function Value({value}) {
  return <code className="setting-value">{literal(value)}</code>;
}

function ParameterGroup({title,rows,node,registry,promptId}) {
  if (!rows.length) return null;
  return <section className="parameter-group"><h4>{title}</h4><table><tbody>{rows.map(({field,old,current})=>{
    const {key,schema,path}=field, meta=registry?.[schema]?.fields?.[key], unit=fieldUnit(field,node);
    const differs=current && meta && Object.hasOwn(meta,"default") && !sameValue(current.value,meta.default);
    const changed=node.status && (!old || !current || !sameValue(old.value,current.value));
    const help=[meta?.description,unit && "단위 · "+unit,path].filter(Boolean).join(" · ");
    const phraseDiff=changed && typeof old?.value==="string" && typeof current?.value==="string" &&
      Math.max(old.value.length,current.value.length)>100;
    const doc=promptId && node.slot==="prompt" && ["system","user_template"].includes(key);
    return <tr key={fieldId(field)} data-field={path}><th scope="row"><span tabIndex={0} data-tip={help}>{fieldName(field,registry)}</span></th>
      <td data-nondefault={differs || undefined}>{doc ? <a href={"#"+promptId}>전문{changed?" · 변경 구절":""} 보기 ↓</a> :
        phraseDiff ? <ConditionDiff before={old.value} after={current.value} pattern={key==="pattern"}/> :
        changed ? <div className="parameter-change"><Value value={old?.value}/><span aria-label="변경 후">→</span><Value value={current?.value}/></div> :
        <Value value={current?.value}/>}
        {differs && <span className="default-difference" tabIndex={0} data-tip={"현재 연산자 스키마의 기본값 · "+literal(meta.default)}>
          {literal(meta.default).length<=28 ? "기본값 "+literal(meta.default) : "기본값과 다름"}</span>}
      </td></tr>;
  })}</tbody></table></section>;
}

export function NodeDetail({node,registry,promptId,evidence,id,onMap}) {
  const old=node.before?.fields || [], current=node.removed?[]:node.fields;
  const previous=new Map(old.map(f=>[fieldId(f),f])), now=new Map(current.map(f=>[fieldId(f),f]));
  const rows=[...new Set([...now.keys(),...previous.keys()])].map(key=>({field:now.get(key)||previous.get(key),current:now.get(key),old:previous.get(key)}));
  const core=new Set(coreFields(node).map(fieldId)), href=traceHref(id,evidence?.link);
  const meta=registry?.[node.slot+"."+node.op];
  return <Panel className="node-detail"><header className="node-detail-heading">
    <div><p className="eyebrow">{pipelineLabels[node.slot] || node.slot}{node.scope && " · "+node.scope}
      {node.position!=null && " · "+(node.position+1)+"번째"}</p><h3>{nodeName(node,registry)} {node.status && <Tag>{node.status}</Tag>}</h3></div>
    <div className="actions">{href && <Button size="small" href={href}>단계별 입출력 →</Button>}
      {onMap && <button type="button" className="text-action" onClick={onMap}>지도에서 보기 ↑</button>}</div>
  </header>{meta?.description && <p className="node-description">{meta.description}</p>}
    {node.op && <p className="operator-id">연산자 <code>{node.op}</code></p>}
    {node.orderChange && <p>처리 순서 {node.orderChange.join(" → ")}</p>}
    <ParameterGroup title="핵심 설정" rows={rows.filter(r=>core.has(fieldId(r.field)))} {...{node,registry,promptId}}/>
    <ParameterGroup title="기타 설정" rows={rows.filter(r=>!core.has(fieldId(r.field)))} {...{node,registry,promptId}}/>
    {!rows.length && <p className="muted">별도 파라미터 없음</p>}
    {node.slot==="parse" && id && node.fields.some(f=>f.key.startsWith("content_ref.")) && <a className="text-action" href={recordTabHref(id,"documents")}>실제 파싱 보기 →</a>}
  </Panel>;
}

function moveNode(e) {
  const button=e.target.closest("[data-node]");
  if (!button) return;
  const buttons=Array.from(e.currentTarget.querySelectorAll("[data-node]")), index=buttons.indexOf(button);
  const next={Home:0, End:buttons.length-1, ArrowDown:index+1, ArrowRight:index+1, ArrowUp:index-1, ArrowLeft:index-1}[e.key];
  if (next!=null) {e.preventDefault();buttons[Math.max(0,Math.min(next,buttons.length-1))].focus();}
}
function NodeCard({node,registry,evidence,selected,choose,detailId,id,number}) {
  const {stage,link}=evidence, loss=stage && Object.values(stage.losses).reduce((a,b)=>a+b,0);
  const label=nodeName(node,registry), summary=coreFields(node).map(f=>summaryText(f,node,registry)).filter(Boolean).slice(0,3);
  return <div className="map-card" data-change={node.status} data-selected={selected || undefined}>
    <button type="button" data-node={node.path} tabIndex={selected?0:-1} aria-pressed={selected}
      aria-controls={detailId} onClick={()=>choose(node)}>
      <strong>{number && <span className="operator-order">{number} </span>}{label}</strong>{node.status && <span className="node-status" title={node.changes?.join("\n")}>{node.status}</span>}
      {summary.length>0 && <small>{summary.map((value,i)=><span key={i}>{value}</span>)}</small>}
    </button>
    {stage?.measured>0 && <a className="pipeline-node-result" href={filteredHref(id,stage.key,"retained","yes")}
      aria-label={`${label} · 남은 문항 ${stage.retained} / ${stage.measured}${loss?" · 탈락 "+loss:""}`}>
      잔존 {stage.retained}{loss>0 && <b>−{loss}</b>}</a>}
    {link && <a className="node-trace-link" href={traceHref(id,link)} aria-label={label+" 단계별 입출력"} data-tip={label+" 단계별 입출력"}>↗</a>}
  </div>;
}
function PipelineMap({nodes,registry,evidence,selected,choose,detailId,id,mapRef}) {
  const lanes=new Map(["색인 구축","질문 처리","부가 설정","삭제된 연산자"].map(name=>[name,new Map()]));
  for (const n of nodes) {
    const groups=lanes.get(n.removed ? "삭제된 연산자" : laneOf(n));
    if (!groups.has(n.group)) groups.set(n.group,[]);
    groups.get(n.group).push(n);
  }
  return <div className="pipeline-map" ref={mapRef} onKeyDown={moveNode}>
    {[...lanes].map(([lane,groups])=>{
      const stations=[...groups];
      if (!stations.length) return null;
      return <section key={lane} className={"pipeline-lane"+(["부가 설정","삭제된 연산자"].includes(lane)?" auxiliary-lane":"")}><h3>{lane}</h3>
        <div className="pipeline-stations">{stations.map(([group,list])=>{
          const [slot,scope]=group.split("/"), parallel=slot==="retrieve" && list.filter(n=>!n.removed).length>1;
          return <div className={"pipeline-station"+(parallel?" parallel-station":"")} key={group}>
            {lane!=="부가 설정" && lane!=="삭제된 연산자" && <h4>{pipelineLabels[slot] || slot}{scope && (!["retrieve","retrieval","fuse"].includes(slot) || stations.filter(([g])=>g.startsWith(slot+"/")).length>1) && <small>{scope}</small>}
              {parallel && <span>병렬</span>}</h4>}
            <div className="station-nodes">{list.map((n,i)=><NodeCard key={n.key} number={!parallel && list.length>1 ? i+1 : undefined} node={n} evidence={evidence.get(n)}
              selected={n===selected} {...{registry,choose,detailId,id}}/>)}</div>
          </div>;
        })}</div>
      </section>;
    })}
  </div>;
}
function ChangeSummary({nodes,registry,choose,diff,available,comparison}) {
  if (!available) return <p className="muted">두 기록의 설정을 함께 확인할 수 없습니다.</p>;
  const changed=nodes.filter(n=>n.status), entries=Object.entries(diff);
  return <div className="pipeline-changes"><details open={changed.length>0 && matchMedia("(min-width: 48em)").matches}><summary>{comparison?"기준":"부모"} 대비 {changed.length}곳 변경</summary>
    {changed.length>0 && <ul>{changed.map(n=><li key={n.key}><button type="button" className="text-action" onClick={()=>choose(n)}>
      {n.scope && n.scope+" · "}{nodeName(n,registry)} {n.position!=null && `(${n.position+1}) `}· {n.status}</button></li>)}</ul>}
    {entries.length>0 && <details className="canonical-changes"><summary>비교한 설정 {entries.length}개</summary>
      {entries.map(([path,[a,b]])=><div key={path} data-change-path={path}><code>{path}</code>
        {typeof a==="string" && typeof b==="string"?<ConditionDiff before={a} after={b} pattern={path.endsWith(".pattern")}/>:
          <div className="parameter-change"><Value value={a}/><span>→</span><Value value={b}/></div>}</div>)}</details>}
  </details></div>;
}

export function PipelineSettings({config,raw,previous,diff={},baseline,available,id,links=noNodes,stages=noNodes,
  requested,onSelect,comparison=false,generate,recordedSystem,baselineSystem}) {
  const schema=useRegistry(), registry=schema.data, uid=useId(), mapRef=useRef(null), detailRef=useRef(null);
  const [local,setLocal]=useState("");
  const nodes=useMemo(()=>pipelineNodes(config,previous,diff),[config,previous,diff]);
  const key=requested ?? local;
  const selected=nodes.find(n=>n.path===key) || (key && nodes.find(n=>n.path.startsWith(key+"."))) ||
    nodes.find(n=>n.status && n.slot==="retrieve") || nodes.find(n=>n.status) || nodes[0];
  const evidence=new Map(nodes.map(n=>[n,nodeEvidence(n,links,stages)]));
  function choose(n) {
    (onSelect || setLocal)(n.path);
    requestAnimationFrame(()=>{detailRef.current?.focus({preventScroll:true});detailRef.current?.scrollIntoView({block:"nearest"});});
  }
  const onMap=()=>mapRef.current?.querySelector('[aria-pressed="true"]')?.focus();
  const prompt=nodes.find(n=>n.slot==="prompt" && !n.removed), docId=uid+"-prompt";
  return <div className="pipeline-settings evidence-stack">
    <Panel className="pipeline-atlas"><SectionHeading title={comparison?"달라진 실험 조건":"파이프라인 지도"}>
      {generate===false && <Tag>검색 평가 · 생성 생략</Tag>}
      {links.length>0 && <span className="map-link-key">↗ 단계별 입출력</span>}
      {comparison && <a className="text-action" href="#comparison-questions">문항별 변화로 이동 ↓</a>}
    </SectionHeading>
      {baseline && <ChangeSummary {...{nodes,registry,choose,diff,available,comparison}}/>}
      <LoadState error={schema.error} retry={schema.reload}/>
      {selected ? <PipelineMap {...{nodes,registry,evidence,selected,choose,id,mapRef}} detailId={uid}/> :
        <Empty>이 기록에는 실행 설정이 저장되어 있지 않습니다.</Empty>}
    </Panel>
    {selected && <div ref={detailRef} tabIndex={-1} id={uid} className="selected-node"><NodeDetail node={selected}
      {...{registry,id,onMap}} evidence={evidence.get(selected)} promptId={docId}/></div>}
    <PromptDocuments prompt={config?.prompt} previous={previous?.prompt} compared={!!(baseline && available)} {...{recordedSystem,baselineSystem}} id={docId} traceHref={traceHref(id,evidence.get(prompt)?.link)}/>
    {(raw!=null || Object.keys(config || {}).length>0) && <Panel as="details" className="raw-settings technical-details">
      <summary>원본 설정({raw!=null?"YAML":"JSON"}) 보기</summary><pre>{raw ?? JSON.stringify(config,null,2)}</pre></Panel>}
  </div>;
}

export function RecordSettings({id,baseline,hasQuestions,generate,params,comparison=false}) {
  const data=useReplayContent(id,"settings",{baseline});
  const pipeline=useReplayContent(id,"pipeline",{}, {enabled:!!(hasQuestions && !comparison)});
  const settings=data.data, available=settings?.config_available.a && settings?.config_available.b;
  return <><LoadState {...data} retry={data.reload}>실행 설정을 읽는 중입니다.</LoadState>
    {settings && <PipelineSettings config={settings.config} raw={settings.yaml} previous={available ? settings.baseline_config : null}
      recordedSystem={settings.recorded_system} baselineSystem={available ? settings.baseline_system : null}
      diff={settings.diff} available={available} links={settings.stage_links}
      stages={pipeline.data?.stages} requested={params && (params.get("node") || "")} onSelect={params && (node=>setRouteParams({node}))}
      baseline={baseline || settings.baseline} generate={generate ?? settings.generate} {...{id,comparison}}/>}
    <LoadState error={pipeline.error} retry={pipeline.reload}/></>;
}

export function StageSettings({row}) {
  const schema=useRegistry(), nodes=traceNodes(row), [key,setKey]=useState("");
  const n=nodes.find(item=>item.key===key) || nodes[0], uid=useId();
  if (!n) return <Empty>이 단계에는 별도 설정이 기록되어 있지 않습니다.</Empty>;
  const prompt=n.slot==="prompt" ? row.config.prompt || row.config : null;
  return <div className="scoped-settings"><LoadState error={schema.error} retry={schema.reload}/>
    {nodes.length>1 && <TabBar label="단계의 연산자" options={nodes.map((item,i)=>[item.key,(i+1)+". "+nodeName(item,schema.data)])}
      value={n.key} onChange={setKey}/>}
    <NodeDetail node={n} registry={schema.data} promptId={prompt ? uid : null}/>
    {prompt && <PromptDocuments prompt={prompt} id={uid}/>}
  </div>;
}
