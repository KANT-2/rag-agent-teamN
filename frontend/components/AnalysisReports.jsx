import { chunkHref } from "../lib/router.js";
import { ConditionMeasures, ReportRow } from "./ReportMeasures.jsx";
import { MetricLabel } from "./MetricLabel.jsx";
import { fieldLabel, fieldUnit, metricHelp, GROUP_LABELS } from "../lib/labels.js";
import {useState} from 'react';
import { useReplayContent, useQueryPage } from '../lib/hooks.js';
import { useSearchQuery } from "../lib/search.js";
import { Field, Select, TextInput } from "./form.jsx";
import { Pager } from "./Pager.jsx";
import { Button, Empty, LoadState, TabBar, Table, Tag, Track } from "./ui.jsx";
import {ComparisonBar,ComparisonBars,ChangeDistribution,TokenComparison} from './EvidenceCharts.jsx';
import { PipelineSettings } from "./PipelineSettings.jsx";
import {DocumentText,StructuredData,ExpandableText} from './ResultData.jsx';
import { MetricCards } from "./RecordSummary.jsx";

const number=value=>typeof value==='number'?value.toLocaleString('ko'):'—';
const coverage=value=>value===true?'근거 충족':value===false?'근거 부족':'미평가';

export function VerificationEvidence({proof={},id}){
 return <div className="verification-evidence"><div className="verification-facts"><div><span>문항 대조</span><strong>{number(proof.questions)}<small>문항</small></strong></div><div><span>청크 대조</span><strong>{number(proof.chunks)}<small>개</small></strong></div><div><span>대조 항목</span><strong>{proof.checks?.length||'—'}<small>개</small></strong></div></div>
 <ul className="verification-checks">{(proof.checks||[]).map(c=><li key={c}><span aria-hidden="true">✓</span>{c}</li>)}{proof.all_chunk_fields&&<li><span aria-hidden="true">✓</span>청크의 모든 필드 대조</li>}</ul>
 <p className="proof-caption">이 내용은 Git에 포함된 대조 자료입니다. 이 서버에서 수행한 재현 이력은 별도로 표시합니다.</p><p className="proof-commit">대조한 코드 <code title={proof.commit}>{proof.commit?.slice(0,12)||'—'}</code></p>
 {proof.question&&<div className="verification-question"><h4>기록된 확인 질문</h4><DocumentText text={proof.question}/><a className="text-action" href={`/records?id=${id}&tab=questions&q=${encodeURIComponent(proof.question_id||proof.question||'')}`}>해당 문항 결과 보기 →</a></div>}
 </div>;
}
function PairedSummary({data,info={}}){
 const [tab,setTab]=useState('coverage'),[reading,setReading]=useState('rationale');
 const note=info.notes?.find(n=>n.content&&typeof n.content==='object')?.content||{};
 const decision=({hold:'보류',adopt:'채택',reject:'기각'}[note.decision]||note.decision||'');
 return <div><section className="report-reading-summary"><div className="section-heading"><h3>기록된 판단</h3>{decision&&<Tag>{decision}</Tag>}</div><TabBar label="기록된 판단" value={reading} onChange={setReading}
    options={[['purpose','검증 목적'],['observation','기록된 관찰'],['rationale',decision==='보류'?'보류 이유':'판단 근거']]}/><p>{(reading==='purpose'?info.description:reading==='observation'?note.observed_result:note.decision_rationale?.replace(/재현(?:용)?\s+커밋\s+[a-f0-9]{40}\.?/g,''))||'이 항목에 대한 설명은 기록되어 있지 않습니다.'}</p></section><p className="report-scope">전체 {data.comparison[0]?.questions}문항 중 정답 근거가 있는 {data.comparison[0]?.scorable}문항을 비교합니다. 독립 전후 판정에서 필수 근거를 모두 확보한 수입니다. {info.context_coverage && <>요약 카드는 최종 문맥 판정이 있는 {info.context_coverage.scored}문항을 셉니다.</>}</p><ChangeDistribution row={data.comparison[0]}/>
<TabBar label="분석 수치" value={tab} onChange={setTab}
    options={[['coverage', '근거 충족도'], ['tokens', '예상 토큰'], ['table', '정확한 수치']]}/>
 {tab==='coverage'?<ComparisonBars rows={data.comparison}/>:tab==='tokens'?<div><TokenComparison rows={data.tokens||[]}/><p className="proof-caption">P95는 비교한 경우의 95%가 이 값 이하였다는 뜻입니다. 저장된 프롬프트 입력과 과거 출력 토큰을 합산한 예상치입니다.</p><p className="proof-caption">이전·현재는 같은 30문항 구성을 비교합니다. 10만 토큰 초과 횟수는 예상치가 한도를 넘은 구성의 수이며, 이번 실행의 신규 API 사용량이 아닙니다.</p></div>:<Table className="analysis-table"><thead><tr><th>문항 구분</th><th className="num">평가 가능</th><th className="num">이전 충족</th><th className="num">현재 충족</th><th className="num">개선</th><th className="num">저하</th></tr></thead><tbody>{data.comparison.map((r,i)=><tr key={i}><th>{r.group}</th><td className="num">{r.scorable}</td><td className="num">{r.before_complete} / {r.scorable}</td><td className="num">{r.after_complete} / {r.scorable}</td><td className="num">{r.gains}</td><td className="num">{r.losses}</td></tr>)}</tbody></Table>}
 <p className="proof-caption">커밋된 분석 자료를 표시했습니다. 평가 가능한 {data.comparison[0]?.scorable}문항의 근거 충족 여부를 비교했으며, 생성 답변의 정답률은 별도 평가가 필요합니다.</p></div>;
}
export function PairedExplorer({id, path}) {
 const search = useSearchQuery();
 const [group, setGroup] = useState(""), [change, setChange] = useState("");
 const [offset, setOffset] = useQueryPage(JSON.stringify([search.query, group, change]));
 const result = useReplayContent(id, "paired_questions", {path, q:search.query, group, change, offset, limit:20}, {keep:true});
 const data = result.data, counts = data?.change_counts;
 return <section className="paired-explorer" aria-label="저장된 문항별 전후 비교">
   <div className="evidence-toolbar"><Field label="비교 문항 검색"><TextInput type="search" {...search.bind} placeholder="문항 ID 또는 질문"/></Field>
     <Field label="문항 집단"><Select value={group} onChange={e=>setGroup(e.target.value)}><option value="">모든 집단</option>
       {data?.groups.map(g=><option key={g} value={g}>{GROUP_LABELS[g] || g}</option>)}</Select></Field></div>
   <TabBar label="필수 근거 변화" value={change} onChange={setChange}
     options={[["","전체"],["improved","개선",counts?.improved],["regressed","저하",counts?.regressed],["same","유지",counts?.same],["unscored","미평가",counts?.unscored]]}/>
   <LoadState {...result} retry={result.reload}>문항별 전후 비교를 읽는 중입니다.</LoadState>
   {!result.loading && !result.error && data && <>
     <Pager offset={offset} total={data.total} onChange={setOffset}/>
     <PairedQuestions key={JSON.stringify([path,search.query,group,change,offset])} id={id} rows={data.items}/>
   </>}
 </section>;
}

function PairedQuestions({rows=[],id}){
 const [selected,setSelected]=useState(0);const row=rows[Math.min(selected,rows.length-1)];
 if(!row)return <Empty>선택한 조건에 맞는 비교 문항이 없습니다.</Empty>;
 const change=r=>typeof r.previous?.complete!=='boolean'||typeof r.new?.complete!=='boolean'?'근거 충족 여부 미평가':r.previous.complete===r.new.complete?'충족 여부 유지':r.new.complete?'근거 충족으로 개선':'근거 부족으로 변경';
 return <div><p className="proof-caption">현재 실행에서 사용한 근거와 입력 토큰을 비교합니다. 근거 충족 여부는 생성 답변의 정답 판정과 별개입니다.</p><div className="content-split paired-question-reader"><div className="item-list" aria-label="비교할 문항">{rows.map((r,i)=><button key={r.id||i} type="button" className="item-option" aria-pressed={selected===i} onClick={()=>setSelected(i)}><small title={r.id}>{GROUP_LABELS[r.group]||'비교 문항'}</small><strong>{r.question}</strong><span>{change(r)}</span></button>)}</div><article className="selected-content"><code>{row.id||row.question_id}</code><h3>{row.question}</h3><div className="paired-state">{[['previous','이전'],['new','현재']].map(([key,label])=><div key={key}><span>{label}</span><strong>{coverage(row[key]?.complete)}</strong><small>입력 {number(row[key]?.input)}토큰 · 근거 {number(row[key]?.count)}개</small></div>)}</div><h4>현재 실행에 사용한 실제 근거</h4>{row.sources?.length?<Table className="analysis-table" scrollClassName="reader-scroll"><thead><tr><th>문서</th><th className="num">PDF 쪽</th><th><span className="sr-only">근거 확인</span></th></tr></thead><tbody>{row.sources.map((s,i)=><tr key={i}><td>{s.source_file||'문서 정보 없음'}</td><td className="num">{s.pdf_page??'—'}</td><td>{s.source||s.chunk_id?<a className="text-action" href={chunkHref(id,s.source||s.chunk_id,s.pdf_page)}>문서와 대조</a>:<span>출처 연결 없음</span>}</td></tr>)}</tbody></Table>:<p className="proof-caption">이 문항에는 실제 근거 목록이 기록되어 있지 않습니다.</p>}</article></div></div>;
}
function EvaluationMetrics({data,id}){
 return <div><MetricCards metrics={data.metrics}/><p>문항 {data.questions?.toLocaleString('ko')}개에 대한 평가 결과입니다.</p><Button href={`/records?id=${id}&tab=questions`}>문항별 결과와 실제 근거 보기</Button></div>;
}
function GenericReport({data}){
 const entries=data&&typeof data==='object'&&!Array.isArray(data)?Object.entries(data).filter(([k])=>!/(^id$|_id$|sha|hash|config_yaml)/.test(k)):[];
 const parts=entries.filter(([,v])=>v&&typeof v==='object');
 const facts=Object.fromEntries(entries.filter(([,v])=>v!=null&&typeof v!=='object'));
 const [selected,setSelected]=useState('');const active=parts.some(([key])=>key===selected)?selected:parts[0]?.[0];
 if(!entries.length)return <div className="reader-scroll"><StructuredData data={data}/></div>;
 return <div>{Object.keys(facts).length>0&&<StructuredData data={facts}/>}<TabBar label="분석 항목" value={active} onChange={setSelected}
    options={parts.map(([key]) => [key, fieldLabel(key)])}/>{active&&<div className="reader-scroll"><StructuredData data={data[active]}/></div>}</div>;
}
function ConfigurationReport({data}){
 const [tab,setTab]=useState('config'),[candidate,setCandidate]=useState('development');
 const selection=data.selection||{};
 const candidates=[['development','기록된 선택'],['simple','단순 묶음'],['with_refill','결과 재충원']].filter(([key])=>selection[key]&&typeof selection[key]==='object');
 const active=candidates.some(([key])=>key===candidate)?candidate:candidates[0]?.[0];
 const chosen=selection[active]||{},groups=chosen.stats||chosen;
 const rows=Object.entries(groups).filter(([,value])=>value&&typeof value==='object'&&typeof value.complete==='number').map(([key,value])=>({name:GROUP_LABELS[key]||key,...value}));
 return <div><TabBar label="설정 탐색" value={tab} onChange={setTab}
    options={[['config', '단계별 실행 설정'], ['selection', '설정 선택 결과']]}/>{tab==='config'?<PipelineSettings config={data.config}/>:<div><h3>설정 탐색 당시의 개발 결과</h3><p className="proof-caption">최종 실험과 별도로 저장된 설정 탐색 자료입니다. 전체 590문항 비교는 ‘근거 충족도 비교’에서 확인하세요.</p>{typeof selection.passed_development_gates==='boolean'&&<p><strong>{selection.passed_development_gates?'개발 기준 통과':'개발 기준 미통과'}</strong></p>}{candidates.length>1&&<TabBar label="설정 선택 결과" value={active} onChange={setCandidate}
    options={candidates}/>}{rows.length?<div className="selection-result-chart">{rows.map((r,i)=><div key={i}><strong>{r.name}</strong><Track value={r.complete} max={r.eligible ?? r.n ?? r.complete}/><span>{number(r.complete)} / {number(r.eligible??r.n)}문항</span></div>)}</div>:<p className="proof-caption">이 설정에 대한 개발 문항 결과는 기록되어 있지 않습니다.</p>}<p className="proof-caption">막대는 평가 가능한 문항 중 필수 근거를 모두 확보한 문항의 비율입니다.</p>{typeof selection.heldout_examined_for_decision==='boolean'&&<p className="proof-caption">최종 확인 질문셋을 설정 선택에 {selection.heldout_examined_for_decision?'사용했습니다.':'사용하지 않았습니다.'}</p>}</div>}</div>;
}

export function AnalysisReport({result,id,info={}}){
 if(result.kind==='paired_summary')return <PairedSummary data={result} info={info}/>;
 if(result.kind==='verification')return <VerificationEvidence proof={result.verification} id={id}/>;
 if(result.pipeline_config)return <PipelineSettings config={result.pipeline_config}/>;
 if(result.kind==='configuration')return <ConfigurationReport data={result}/>;
 if(result.kind==='paired_questions')return <PairedExplorer id={id} path={result.path}/>;
 if(result.kind==='evaluation')return <EvaluationMetrics data={result} id={id}/>;
 if(result.text)return <DocumentText text={result.text}/>;
 return <GenericReport data={result.data||result.items||[]}/>;
}

function StoredValue({value,complete=false}){
 if(value==null)return <span className="muted">기록 없음</span>;
 if(typeof value==='boolean')return <span>{value?'예':'아니오'}</span>;
 if(typeof value==='number')return <span>{value.toLocaleString('ko',{maximumFractionDigits:7})}</span>;
 return <div className="material-text">{String(value).length>1600?(complete?<div className="material-long-text">{String(value)}</div>:<ExpandableText text={String(value)} length={1600}/>):<DocumentText text={String(value)}/>}</div>;
}
function MaterialObject({entries=[],node=[],onNode}){
 const [identifiers,setIdentifiers]=useState(false);
 const technical=entry=>/(^id$|_id$|sha|hash|commit|^work$|^index$|^run$|^trace$|experiment)/i.test(entry.key);
 const values=entries.filter(e=>e.type==='value'&&!technical(e)),proof=entries.filter(e=>e.type==='value'&&technical(e)),branches=entries.filter(e=>e.type!=='value');
 return <div>{values.length>0&&<dl className="material-facts">{values.map(entry=><div key={entry.key}><dt>{metricHelp(entry.key)?<MetricLabel metric={entry.key}/>:fieldLabel(String(entry.key))===String(entry.key).replace(/_/g,' ')?entry.label:fieldLabel(String(entry.key))}</dt><dd><StoredValue value={entry.value}/></dd></div>)}</dl>}{branches.length>0&&<div className="material-branches" aria-label="분석 세부 항목">{branches.map(entry=><button type="button" key={entry.key} onClick={()=>onNode([...node,entry.key])}><strong>{entry.label}</strong><span>{entry.count?.toLocaleString('ko')}{entry.type==='text'?'자 · 본문 열기':'개 항목'}</span></button>)}</div>}{proof.length>0&&<div className="material-provenance"><button type="button" className="text-action" aria-expanded={identifiers} onClick={()=>setIdentifiers(!identifiers)}>출처 식별자 {proof.length}개 {identifiers?'접기':'보기'}</button>{identifiers&&<dl className="material-facts">{proof.map(entry=><div key={entry.key}><dt>{entry.label}</dt><dd><StoredValue value={entry.value}/></dd></div>)}</dl>}</div>}</div>;
}
function LocalMaterial({value}){
 const [node,setNode]=useState([]);let current=value;for(const part of node)current=current?.[part];
 if(!node.length && current && Object.keys(current).some(k=>k.endsWith("_complete") && k.slice(0,-9)+"_prompt_tokens" in current)) return <ReportRow row={current}/>;
 if(current&&typeof current==='object'){
  const entries=Object.entries(current).map(([key,item])=>({key:Array.isArray(current)?Number(key):key,label:Array.isArray(current)?`항목 ${Number(key)+1}`:fieldLabel(key),type:item&&typeof item==='object'?'object':'value',count:item&&typeof item==='object'?Object.keys(item).length:null,value:item}));
  return <div>{node.length>0&&<Button type="button" size="small" onClick={()=>setNode(node.slice(0,-1))}>상위 항목</Button>}<MaterialObject entries={entries} node={node} onNode={setNode}/></div>;
 }
 return <StoredValue value={current}/>;
}
export function MaterialReader({result,onNode,onExpand,recordId,path,query=''}){
 const [selected,setSelected]=useState(0);
 const detail = useReplayContent(recordId, 'reports', {
   path, node: result.node?.length ? JSON.stringify(result.node) : undefined, q: query,
   offset: (result.offset || 0) + selected, limit: 1, include_catalog: false, complete: true,
 }, {
   enabled: !!(result.summary_only && result.items?.length),
 });
 if(result.pipeline_config && !query)return <PipelineSettings config={result.pipeline_config}/>;
 if(result.kind==='material_object'&&!result.entries?.length)return <Empty>조건에 맞는 항목이 없습니다.</Empty>;
 if(result.kind==='material_object')return <MaterialObject entries={result.entries} node={result.node} onNode={onNode}/>;
 if(result.kind==='material_scalar')return <div><StoredValue value={result.value} complete={result.complete}/>{result.complete===false&&<div className="material-text-preview"><p>전체 {result.text_length.toLocaleString('ko')}자 중 앞부분을 보여줍니다.</p><Button type="button" onClick={onExpand}>전체 본문 불러오기</Button></div>}</div>;
 const rows=result.items||[],row=rows[Math.min(selected,rows.length-1)];
 if(!rows.length)return <Empty>조건에 맞는 항목이 없습니다.</Empty>;
 const title=(r,i)=>r&&typeof r==='object'?(r.question||r.q||r.source_file||r.file||r.question_id||r.id||`항목 ${(result.offset||0)+i+1}`):`항목 ${(result.offset||0)+i+1}`;
 return <div className="content-split material-row-reader"><div className="item-list" aria-label="분석 항목 선택">{rows.map((r,i)=><button className="item-option" type="button" key={i} aria-pressed={selected===i} onClick={()=>setSelected(i)}><small>{GROUP_LABELS[r?.group||r?.cohort]||`항목 ${(result.offset||0)+i+1}`}</small><strong>{title(r,i)}</strong>{(r?.pdf_page||r?.page)&&<span>PDF {r.pdf_page||r.page}쪽</span>}</button>)}</div><article className="selected-content" key={selected}><h3>{title(row,selected)}</h3><LoadState loading={detail.loading} error={detail.error} retry={detail.reload}>선택한 항목의 전체 내용을 읽는 중입니다.</LoadState>{!detail.loading&&!detail.error&&<LocalMaterial value={result.summary_only?detail.data?.items?.[0]:row}/>}</article></div>;
}
export function StudyOverview({study,info,onOpenMaterial}){
 const [view,setView]=useState('reading'),[allComparisons,setAllComparisons]=useState(false);
 const comparisons=study.comparisons||[],max=Math.max(1,...comparisons.flatMap(r=>[r.before,r.after]));
 return <div className="study-reading"><section className="study-purpose"><span className="eyebrow">기록된 검증 목적</span><h3>{info.description||'이 보고서에는 검증 목적이 별도로 기록되어 있지 않습니다.'}</h3></section>{info.condition_measures && <ConditionMeasures rows={info.condition_measures.rows} aggregate/>}<div className="study-highlights">{(study.highlights||[]).map(metric=><div key={metric.key}><MetricLabel metric={metric.key} label={metricHelp(metric.key)?.label||metric.label}/><strong>{metric.value.toLocaleString('ko',{maximumFractionDigits:5})}{metric.denominator!=null&&<span className="study-denominator"> / {metric.denominator.toLocaleString('ko')}</span>}<small>{fieldUnit(metric.key)||metric.unit}</small></strong></div>)}</div><p className="proof-caption">아래 수치는 커밋된 보고서의 요약 값입니다. 실험마다 대상과 판정 방법이 다르므로 서로 다른 보고서의 값을 같은 정답률로 해석하지 마세요.</p><TabBar label="결과 요약" value={view} onChange={setView}
    options={[['reading', '결과 읽기'], ['measurements', '기록된 전체 수치'], ['scope', '확인 범위·한계']]}/>
 {view==='reading'?<>{comparisons.length>0?<div className="study-comparison-chart"><div className="chart-legend"><span><i className="before"/>이전</span><span><i className="after"/>이후</span><small>같은 항목의 저장된 전후 수치</small></div>{comparisons.slice(0,allComparisons?comparisons.length:8).map((row,i)=><div className="study-comparison-row" key={i}><strong>{row.label}{row.n?<small>{row.n}문항 대상</small>:null}</strong><div className="bar-pair">{[['before','이전'],['after','이후']].map(([key,label])=><ComparisonBar key={key} before={key === "before"} value={row[key]} max={max} label={`${label} ${row[key]}${row.unit}`}/>)}</div><span>{row.unit}</span></div>)}{comparisons.length>8&&<Button type="button" size="small" onClick={()=>setAllComparisons(!allComparisons)}>{allComparisons?'대표 비교만 보기':`비교 전체 ${comparisons.length}개 보기`}</Button>}</div>:<div className="study-reading-next"><h3>실제 비교 자료로 이어서 확인하세요</h3><p>요약에 없는 판단을 덧붙이지 않았습니다. 문항별 답변·검색 근거와 상세 비교 결과를 열어 관찰 내용을 확인할 수 있습니다.</p></div>}{(study.facts||[]).length>0&&<ul className="study-scope-list">{study.facts.map((fact,i)=><li key={i}>{fact}</li>)}</ul>}{study.primary_path&&<Button type="button" onClick={()=>onOpenMaterial(study.primary_path)}>결과 요약의 세부 근거 보기</Button>}</>:view==='measurements'?<dl className="material-facts">{(study.measurements||[]).map(metric=><div key={metric.key}><dt><MetricLabel metric={metric.key} label={metricHelp(metric.key)?.label||metric.label}/></dt><dd>{metric.value.toLocaleString('ko',{maximumFractionDigits:7})} {fieldUnit(metric.key)||metric.unit}</dd></div>)}</dl>:<div>{(study.limits||[]).length?study.limits.map((item,i)=>typeof item==='string'?<p className="study-scope-note" key={i}>{item}</p>:<section className="study-limit" key={i}><h4>{item.label}</h4><DocumentText text={item.text}/><button className="text-action" type="button" onClick={()=>onOpenMaterial(item.source)}>이 설명의 자료 열기</button></section>):<p>판정 방법이나 한계에 대한 별도 요약이 없습니다. 상세 자료의 실험 계획·검증 항목을 확인하세요.</p>}<p className="proof-caption">이 화면은 저장된 분석 내용을 읽기 위한 화면입니다. 이 서버에서의 재현 성공 여부는 재현 이력에서 확인합니다.</p></div>}
 </div>;
}
