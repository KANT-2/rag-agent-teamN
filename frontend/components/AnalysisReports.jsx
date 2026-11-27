import {useState} from 'react';
import {ComparisonBars,ChangeDistribution,TokenComparison} from './EvidenceCharts.jsx';
import {SettingsInspector} from './SettingsInspector.jsx';
import {DocumentText,StructuredData,fieldLabel} from './ResultData.jsx';
import {MetricLabel} from './MetricLabel.jsx';
import {METRICS,fmtMetric} from '../lib/records.js';
const GROUP_LABELS={general:'일반 개발',reasoning:'추론 개발',reason_dev:'추론 개발',reason_holdout:'추론 최종 확인',general_holdout:'일반 최종 확인',official:'공식 문항',development:'개발 질문셋',holdout:'최종 확인'};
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
 return <div><section className="report-reading-summary"><div className="section-heading"><h3>기록된 판단</h3>{decision&&<span className="subtle-badge">{decision}</span>}</div><div className="reader-tabs">{[['purpose','검증 목적'],['observation','기록된 관찰'],['rationale',decision==='보류'?'보류 이유':'판단 근거']].map(([key,label])=><button key={key} type="button" aria-pressed={reading===key} onClick={()=>setReading(key)}>{label}</button>)}</div><p>{(reading==='purpose'?info.description:reading==='observation'?note.observed_result:note.decision_rationale?.replace(/재현(?:용)?\s+커밋\s+[a-f0-9]{40}\.?/g,''))||'이 항목에 대한 설명은 기록되어 있지 않습니다.'}</p></section><p className="report-scope">전체 {data.comparison[0]?.questions}문항 중 정답 근거가 있는 {data.comparison[0]?.scorable}문항을 비교합니다. 개선·저하는 필수 근거를 모두 확보했는지를 뜻합니다.</p><ChangeDistribution row={data.comparison[0]}/>
<div className="reader-tabs"><button type="button" aria-pressed={tab==='coverage'} onClick={()=>setTab('coverage')}>근거 충족도</button><button type="button" aria-pressed={tab==='tokens'} onClick={()=>setTab('tokens')}>예상 토큰</button><button type="button" aria-pressed={tab==='table'} onClick={()=>setTab('table')}>정확한 수치</button></div>
 {tab==='coverage'?<ComparisonBars rows={data.comparison}/>:tab==='tokens'?<div><TokenComparison rows={data.tokens||[]}/><p className="proof-caption">P95는 비교한 경우의 95%가 이 값 이하였다는 뜻입니다. 저장된 프롬프트 입력과 과거 출력 토큰을 합산한 예상치입니다.</p><p className="proof-caption">이전·현재는 같은 30문항 구성을 비교합니다. 10만 토큰 초과 횟수는 예상치가 한도를 넘은 구성의 수이며, 이번 실행의 신규 API 사용량이 아닙니다.</p></div>:<div className="table-scroll"><table className="analysis-table"><thead><tr><th>문항 구분</th><th>평가 가능</th><th>이전 충족</th><th>현재 충족</th><th>개선</th><th>저하</th></tr></thead><tbody>{data.comparison.map((r,i)=><tr key={i}><th>{r.group}</th><td>{r.scorable}</td><td>{r.before_complete}</td><td>{r.after_complete}</td><td>{r.gains}</td><td>{r.losses}</td></tr>)}</tbody></table></div>}
 <p className="proof-caption">커밋된 분석 자료를 표시했습니다. 평가 가능한 {data.comparison[0]?.scorable}문항의 근거 충족 여부를 비교했으며, 생성 답변의 정답률은 별도 평가가 필요합니다.</p></div>;
}
function PairedQuestions({rows=[],id}){
 const [selected,setSelected]=useState(0);const row=rows[Math.min(selected,rows.length-1)];
 if(!row)return <p className="empty">저장된 문항이 없습니다.</p>;
 const change=r=>typeof r.previous?.complete!=='boolean'||typeof r.new?.complete!=='boolean'?'근거 충족 여부 미평가':r.previous.complete===r.new.complete?'충족 여부 유지':r.new.complete?'근거 충족으로 개선':'근거 부족으로 변경';
 return <div><p className="proof-caption">현재 실행에서 사용한 근거와 입력 토큰을 비교합니다. 근거 충족 여부는 생성 답변의 정답 판정과 별개입니다.</p><div className="content-split paired-question-reader"><div className="item-list" aria-label="비교할 문항">{rows.map((r,i)=><button key={r.id||i} type="button" className="item-option" aria-pressed={selected===i} onClick={()=>setSelected(i)}><small title={r.id}>{GROUP_LABELS[r.group]||'비교 문항'}</small><strong>{r.question}</strong><span>{change(r)}</span></button>)}</div><article className="selected-content"><h3>{row.question}</h3><div className="paired-state">{[['previous','이전'],['new','현재']].map(([key,label])=><div key={key}><span>{label}</span><strong>{coverage(row[key]?.complete)}</strong><small>입력 {number(row[key]?.input)}토큰 · 근거 {number(row[key]?.count)}개</small></div>)}</div><h4>현재 실행에 사용한 실제 근거</h4>{row.sources?.length?<div className="table-scroll reader-scroll"><table className="analysis-table"><thead><tr><th>문서</th><th>PDF 쪽</th><th><span className="sr-only">근거 확인</span></th></tr></thead><tbody>{row.sources.map((s,i)=><tr key={i}><td>{s.source_file||'문서 정보 없음'}</td><td>{s.pdf_page??'—'}</td><td>{s.source||s.chunk_id?<a className="text-action" href={`/records?id=${id}&tab=chunks&q=${encodeURIComponent(s.source||s.chunk_id)}`}>문서와 대조</a>:<span>출처 연결 없음</span>}</td></tr>)}</tbody></table></div>:<p className="proof-caption">이 문항에는 실제 근거 목록이 기록되어 있지 않습니다.</p>}</article></div></div>;
}
function EvaluationMetrics({data,id}){
 return <div><div className="evaluation-report-metrics">{METRICS.filter(m=>data.metrics?.[m.key]!=null).slice(0,8).map(m=><div key={m.key}><MetricLabel metric={m.key}/><strong>{fmtMetric(m.key,data.metrics[m.key])}</strong></div>)}</div><p>문항 {data.questions?.toLocaleString('ko')}개에 대한 평가 결과입니다.</p><a className="btn" href={`/records?id=${id}&tab=questions`}>문항별 결과와 실제 근거 보기</a></div>;
}
function GenericReport({data}){
 const entries=data&&typeof data==='object'&&!Array.isArray(data)?Object.entries(data).filter(([k])=>!/(^id$|_id$|sha|hash|config_yaml)/.test(k)):[];
 const parts=entries.filter(([,v])=>v&&typeof v==='object');
 const facts=Object.fromEntries(entries.filter(([,v])=>v!=null&&typeof v!=='object'));
 const [selected,setSelected]=useState('');const active=parts.some(([key])=>key===selected)?selected:parts[0]?.[0];
 if(!entries.length)return <div className="reader-scroll"><StructuredData data={data}/></div>;
 return <div>{Object.keys(facts).length>0&&<StructuredData data={facts}/>}<div className="reader-tabs">{parts.map(([key])=><button key={key} type="button" aria-pressed={key===active} onClick={()=>setSelected(key)}>{fieldLabel(key)}</button>)}</div>{active&&<div className="reader-scroll"><StructuredData data={data[active]}/></div>}</div>;
}
function ConfigurationReport({data}){
 const [tab,setTab]=useState('config'),[candidate,setCandidate]=useState('development');
 const selection=data.selection||{};
 const candidates=[['development','기록된 선택'],['simple','단순 묶음'],['with_refill','결과 재충원']].filter(([key])=>selection[key]&&typeof selection[key]==='object');
 const active=candidates.some(([key])=>key===candidate)?candidate:candidates[0]?.[0];
 const chosen=selection[active]||{},groups=chosen.stats||chosen;
 const rows=Object.entries(groups).filter(([,value])=>value&&typeof value==='object'&&typeof value.complete==='number').map(([key,value])=>({name:GROUP_LABELS[key]||key,...value}));
 return <div><div className="reader-tabs"><button type="button" aria-pressed={tab==='config'} onClick={()=>setTab('config')}>단계별 실행 설정</button><button type="button" aria-pressed={tab==='selection'} onClick={()=>setTab('selection')}>설정 선택 결과</button></div>{tab==='config'?<SettingsInspector config={data.config}/>:<div><h3>설정 탐색 당시의 개발 결과</h3><p className="proof-caption">최종 실험과 별도로 저장된 설정 탐색 자료입니다. 전체 590문항 비교는 ‘근거 충족도 비교’에서 확인하세요.</p>{typeof selection.passed_development_gates==='boolean'&&<p><strong>{selection.passed_development_gates?'개발 기준 통과':'개발 기준 미통과'}</strong></p>}{candidates.length>1&&<div className="reader-tabs">{candidates.map(([key,label])=><button type="button" key={key} aria-pressed={active===key} onClick={()=>setCandidate(key)}>{label}</button>)}</div>}{rows.length?<div className="selection-result-chart">{rows.map((r,i)=><div key={i}><strong>{r.name}</strong><div><i style={{width:`${Math.min(100,r.complete/Math.max(1,r.eligible??r.n??r.complete)*100)}%`}}/></div><span>{number(r.complete)} / {number(r.eligible??r.n)}문항</span></div>)}</div>:<p className="proof-caption">이 설정에 대한 개발 문항 결과는 기록되어 있지 않습니다.</p>}<p className="proof-caption">막대는 평가 가능한 문항 중 필수 근거를 모두 확보한 문항의 비율입니다.</p>{typeof selection.heldout_examined_for_decision==='boolean'&&<p className="proof-caption">최종 확인 질문셋을 설정 선택에 {selection.heldout_examined_for_decision?'사용했습니다.':'사용하지 않았습니다.'}</p>}</div>}</div>;
}

export function AnalysisReport({result,id,info={}}){
 if(result.kind==='paired_summary')return <PairedSummary data={result} info={info}/>;
 if(result.kind==='verification')return <VerificationEvidence proof={result.verification} id={id}/>;
 if(result.kind==='configuration')return <ConfigurationReport data={result}/>;
 if(result.kind==='paired_questions')return <PairedQuestions rows={result.items} id={id}/>;
 if(result.kind==='evaluation')return <EvaluationMetrics data={result} id={id}/>;
 if(result.text)return <DocumentText text={result.text}/>;
 return <GenericReport data={result.data||result.items||[]}/>;
}
