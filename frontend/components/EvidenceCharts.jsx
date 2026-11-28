import { Empty, Tag, Track } from "./ui.jsx";
export function ProcessingFlow({id,summary={},active}) {
 const nodes=[['documents','원본 문서',summary.documents,'개'],['documents','페이지 파싱',summary.pages,'쪽'],['chunks','청크',summary.chunks,'개'],['vectors','임베딩',summary.vectors,'개']];
 return <div className="processing-flow" aria-label="문서 처리 흐름">{nodes.map(([tab,label,n,unit],i)=><a className={active===i?'is-active':''} key={label} href={`/records?id=${id}&tab=${tab}`}><span className="flow-number">{i+1}</span><span className="flow-label">{label}</span><strong>{n==null?'—':n.toLocaleString('ko')}<small>{unit}</small></strong>{i<3&&<span className="flow-arrow" aria-hidden="true">→</span>}</a>)}</div>;
}

export function ComparisonBar({value,max,before=false,label,threshold}){
 return <div className="bar-with-value" aria-label={label}><Track className="chart-track" value={value} max={max} before={before} threshold={threshold}/><span className="chart-value">{typeof value==='number'?value.toLocaleString('ko'):'—'}</span></div>;
}
export function ComparisonBars({rows=[]}) {
 const max=Math.max(1,...rows.flatMap(r=>[r.scorable??r.questions??0,r.before_complete||0,r.after_complete||0]));
 return <div className="comparison-chart" role="group" aria-label="이전 실행과 현재 실행의 근거 충족 문항 수 비교"><div className="chart-legend"><span><i className="before"/>이전</span><span><i className="after"/>현재</span><small>근거를 모두 찾은 문항 수 · 같은 눈금으로 비교</small></div>{rows.map((r,i)=><div className="comparison-chart-row" key={i}><div><strong>{r.group}</strong><small>{r.scorable??r.questions??'—'}문항 평가</small></div><div className="bar-pair"><ComparisonBar value={r.before_complete} max={max} before label={`이전 ${r.before_complete??'미측정'}문항`}/><ComparisonBar value={r.after_complete} max={max} label={`현재 ${r.after_complete??'미측정'}문항`}/></div><Tag className="change-pill">{[r.gains?`개선 ${r.gains}`:'',r.losses?`저하 ${r.losses}`:''].filter(Boolean).join(' · ')||'변화 없음'}</Tag></div>)}</div>;
}
export function TokenComparison({rows=[]}){
 if(!rows.length)return <Empty>30문항 예상 토큰 비교가 기록되어 있지 않습니다.</Empty>;
 const max=Math.max(100000,...rows.flatMap(r=>[r.before_p95||0,r.after_p95||0]));
 const labels={'30g0r':'일반 30문항','0g30r':'추론 30문항','15g15r':'일반 15 + 추론 15','24g6r':'일반 24 + 추론 6'};
 return <div className="comparison-chart token-budget-chart" role="group" aria-label="개발 질문셋 30문항의 예상 P95 토큰 비교"><div className="chart-legend"><span><i className="before"/>이전</span><span><i className="after"/>현재</span><small>예상 P95 토큰 · 10만 토큰 기준</small></div>{rows.map((r,i)=><div className="comparison-chart-row" key={i}><div><strong>{labels[r.scenario]||r.scenario}</strong><small>30문항 구성</small></div><div className="bar-pair"><ComparisonBar value={r.before_p95} max={max} threshold={100000} before label={`이전 예상 P95 ${r.before_p95??'미측정'}토큰`}/><ComparisonBar value={r.after_p95} max={max} threshold={100000} label={`현재 예상 P95 ${r.after_p95??'미측정'}토큰`}/></div><Tag className="change-pill" tone={r.after_over > 0 ? "err" : "neutral"}>10만 초과 {r.before_over??'—'} → {r.after_over??'—'} / {r.batches??'—'}회</Tag></div>)}</div>;
}

export function ChangeDistribution({row}) {
 if(!row)return null;
 const total=row.scorable||row.questions||1,gain=row.gains||0,loss=row.losses||0,same=Math.max(0,total-gain-loss);
 return <div className="change-distribution"><div className="change-counts"><div><span>개선</span><strong>{gain}<small>문항</small></strong></div><div><span>저하</span><strong>{loss}<small>문항</small></strong></div><div><span>변화 없음</span><strong>{same}<small>문항</small></strong></div></div><svg className="change-track" viewBox={`0 0 ${total} 1`} preserveAspectRatio="none" role="img" aria-label={`개선 ${gain}, 저하 ${loss}, 변화 없음 ${same}문항`}>
   <rect className="gained" width={gain} height="1"/>
   <rect className="lost" x={gain} width={loss} height="1"/>
   <rect className="same" x={gain+loss} width={same} height="1"/>
 </svg></div>;
}

export function VectorHeatmap({vector=[],row=0}) {
 const max=Math.max(...vector.map(Math.abs),.00001),step=Math.ceil(vector.length/96)||1;
 return <span className="single-vector-heatmap" role="img" aria-label={`벡터 ${row}번의 ${vector.length}차원 분포`}>
   {Array.from({length: Math.ceil(vector.length / step)}, (_, i) => {
     const start = i * step, sample = vector.slice(start, start + step);
     const mean = sample.reduce((sum, n) => sum + n, 0) / sample.length;
     return <svg key={start} className={mean < 0 ? "negative" : "positive"} aria-hidden="true"
       data-tip={`차원 ${start}~${start + sample.length - 1} · 평균 ${mean.toFixed(5)}`}>
       <rect width="100%" height="100%" fillOpacity={.18 + Math.abs(mean) / max * .82}/>
     </svg>;
   })}
 </span>;
}
