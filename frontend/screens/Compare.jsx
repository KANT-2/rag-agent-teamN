import { useState } from "react";
import { Field, Select } from "../components/form.jsx";
import { Button, LoadState, ScreenTitle, Tag } from "../components/ui.jsx";
import { MetricLabel } from "../components/MetricLabel.jsx";
import { StructuredData, fieldLabel } from "../components/ResultData.jsx";
import { Pager } from "../components/RecordEvidence.jsx";
import { api } from "../lib/api.js";
import { useAsync } from "../lib/hooks.js";
import { METRICS, deltaDirection, fmtDelta, fmtMetric, recordHref, volatileMetric } from "../lib/records.js";
import { href, setRouteParams, useRoute } from "../lib/router.js";

function Picker({a,b,records}) {
 const [left,setLeft]=useState(a||''),[right,setRight]=useState(b||'');
 const input=(value,onChange,label)=> <Field label={label}><Select value={value} onChange={e=>onChange(e.target.value)}><option value="">실험을 선택하세요</option>{value&&!records.some(r=>r.record_id===value)&&<option value={value}>선택한 실험</option>}{records.map(r=><option value={r.record_id} key={r.record_id}>{r.title}</option>)}</Select></Field>;
 return <form className="panel compare-picker" onSubmit={e=>{e.preventDefault();setRouteParams({a:left,b:right});}}>{input(left,setLeft,'A · 기준 실험')}<div className="compare-versus">VS</div>{input(right,setRight,'B · 비교할 실험')}<Button type="submit" className="btn btn-primary" disabled={!left||!right||left===right}>결과 비교</Button>{left&&right&&left===right&&<p className="comparison-hint" role="status">서로 다른 실험 두 개를 선택하세요.</p>}</form>;
}
function MetricComparison({metrics}) {
 const keys=[...METRICS.map(m=>m.key).filter(k=>metrics[k]),...Object.keys(metrics).filter(k=>!METRICS.some(m=>m.key===k)&&metrics[k].delta!==null&&!volatileMetric(k))];
 return <section className="panel"><div className="panel-heading"><div><h2>결과 지표</h2><p>A와 B의 측정값과 차이를 비교합니다.</p></div></div>{keys.length?<div className="table-scroll"><table className="result-table metric-comparison-table"><thead><tr><th>지표</th><th>A · 기준</th><th>B · 비교</th><th>변화</th></tr></thead><tbody>{keys.map(key=>{const d=metrics[key],direction=deltaDirection(key,d.delta);return <tr key={key}><th><MetricLabel metric={key} label={METRICS.find(m=>m.key===key)?.label||fieldLabel(key)}/></th><td>{fmtMetric(key,d.a)}</td><td>{fmtMetric(key,d.b)}</td><td className={direction?`delta-${direction}`:''}>{d.delta==null?'비교 불가':fmtDelta(key,d.delta)}</td></tr>;})}</tbody></table></div>:<div className="empty-state"><strong>함께 비교할 수 있는 측정 지표가 없습니다.</strong><p>아래 설정 차이와 첨부된 분석 자료를 확인하세요.</p></div>}</section>;
}
function SettingsComparison({diff}) {
 const rows=Object.entries(diff||{}).filter(([path])=>!path.includes('content_ref'));
 const names={parse:'파싱',chunking:'청킹',indexes:'임베딩',query:'질문 처리',retrieval:'검색',post:'재정렬',context:'근거 선택',generation:'답변 생성',validation:'검증'};
 return <section className="panel"><div className="panel-heading"><h2>달라진 실험 조건</h2><span className="subtle-badge">{rows.length}개</span></div>{rows.length?<div className="setting-differences">{rows.map(([path,[a,b]])=><article key={path}><h3>{names[path.split('.')[0]]||fieldLabel(path.split('.')[0])} · {fieldLabel(path.split('.').at(-1))}</h3><div className="difference-pair"><section><span className="eyebrow">A · 기준</span><StructuredData data={a}/></section><section><span className="eyebrow">B · 비교</span><StructuredData data={b}/></section></div></article>)}</div>:<p className="muted">저장된 파이프라인의 실행 조건이 같습니다.</p>}</section>;
}
function ChangedQuestions({questions}) {
 const [offset,setOffset]=useState(0),{counts,changes}=questions;
 return <section className="panel"><div className="panel-heading"><h2>문항별 변화</h2></div><div className="comparison-counts">{[['검색 개선',counts.improved,'positive'],['검색 저하',counts.regressed,'negative'],['검색 순서 변경',counts.retrieval_changed],['답변 변경',counts.answer_changed]].map(([label,n,tone])=><div key={label}><span>{label}</span><strong className={tone||''}>{n}</strong></div>)}</div>
  {changes.length?<><div className="table-scroll"><table className="result-table"><thead><tr><th>문항</th><th>A 첫 정답</th><th>B 첫 정답</th><th>변화</th></tr></thead><tbody>{changes.slice(offset,offset+20).map(c=><tr key={`${c.question_id}-${c.repeat}`}><td><small className="record-dataset">{c.question_id}</small>{c.question}</td><td>{c.first_gold_rank[0]?`${c.first_gold_rank[0]}위`:'없음'}</td><td>{c.first_gold_rank[1]?`${c.first_gold_rank[1]}위`:'없음'}</td><td>{c.direction==='improved'?<Tag className="tag-ok">개선</Tag>:c.direction==='regressed'?<Tag className="tag-err">저하</Tag>:<Tag>{c.answer_changed?'답변 변경':'검색 변경'}</Tag>}</td></tr>)}</tbody></table></div><Pager offset={offset} total={changes.length} onChange={setOffset}/></>:<div className="small-empty"><strong>공통 문항에서 달라진 결과가 없습니다.</strong>{(counts.only_a>0||counts.only_b>0)&&<p>A에만 있는 문항 {counts.only_a}개 · B에만 있는 문항 {counts.only_b}개</p>}</div>}
 </section>;
}
export function Compare({active}) {
 const {params}=useRoute(),a=params.get('a'),b=params.get('b');
 const catalog=useAsync(signal=>api('/replays',{signal,query:{scope:'experiments',limit:200}}),[],{enabled:active});
 const result=useAsync(signal=>api('/replays/compare',{signal,query:{a,b}}),[a,b],{enabled:!!(active&&a&&b),keep:false});
 const data=result.data;
 return <section id="view-compare" className="view-section lab-page compare-page"><header className="page-head"><div><p className="eyebrow">COMPARISON</p><ScreenTitle>실험 비교</ScreenTitle><p>조건과 결과를 나란히 놓고, 개선된 문항과 달라진 근거를 확인합니다.</p></div><a className="btn" href={href('records')}>실험 목록</a></header>
  <Picker key={`${a}-${b}`} a={a} b={b} records={catalog.data?.records||[]}/><LoadState loading={result.loading} error={result.error} retry={result.reload}>두 실험을 비교하는 중입니다.</LoadState>
  {!a&&!b&&<section className="panel compare-empty"><div className="compare-empty-symbol" aria-hidden="true"><i/><i/></div><h2>어떤 변경이 효과가 있었나요?</h2><p>위에서 기준 실험과 비교할 실험을 선택하세요.<br/>파싱·청킹·검색 조건과 문항별 결과를 함께 비교합니다.</p></section>}
  {data&&<div className="evidence-stack"><div className="comparison-records">{[['A','기준 실험',data.a],['B','비교 실험',data.b]].map(([letter,label,r])=><article className="panel" key={letter}><span className="compare-letter">{letter}</span><div><p className="eyebrow">{label}</p><h2><a href={recordHref(r.record_id)}>{r.title}</a></h2><p>{r.dataset_name||'분석 보고서'}</p></div></article>)}</div>{!data.same_dataset&&<p className="notice">서로 다른 데이터셋의 기록입니다. 점수 차이는 동일한 문항에 대한 비교가 아닐 수 있습니다.</p>}<MetricComparison metrics={data.metrics}/><SettingsComparison diff={data.config}/><ChangedQuestions questions={data.questions}/></div>}
 </section>;
}
