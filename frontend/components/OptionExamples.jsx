import { useEffect, useMemo, useState } from 'react';
import { Field, TextInput, Checkbox } from './form.jsx';
import { Button, Status, Track } from './ui.jsx';
import { PdfSourceLinks } from './previews.jsx';
import { api } from '../lib/api.js';
import { useAsync } from '../lib/hooks.js';
import { settingChangeStory, settingChanges } from '../lib/setting-story.js';

const localParsers=new Set(['pymupdf','pdfplumber','pymupdf4llm']);
const importsChunks=config=>(config?.levels || []).some(level=>(level.steps || []).some(step=>step?.op==='manual'));
// 외부에서 만든 결과를 가져오는 방식(문서 읽기, 조각 나누기의 manual)은 붙여 넣은 JSON이 있어야 해서 자동 예시를 부르지 않는다.
export const supportsExample=body=>body.stage==='parse' ? [body.current,body.changed].every(config=>!config?.op || localParsers.has(config.op))
  : body.stage==='chunking' ? ![body.current,body.changed].some(importsChunks) : true;

export function CostNote({ quote }) {
  if (!quote) return <span>예상 $0  1~12초</span>;
  return <span>예상 {quote.usd == null ? '비용: 모델 단가 미등록' : `$${quote.usd.toFixed(6)}`}  {quote.seconds.join('~')}초
    {quote.usd > 0 && <small>  입력 토큰 상한으로 잡은 추정이에요.</small>}</span>;
}
function Side({ data, label, other }) {
  const rows=data?.rows || [];
  const max=Math.max(.00001,...rows.map(row=>Number(row.score ?? row.similarity ?? 0)));
  return <section className="example-side" aria-label={label}><h4>{label}</h4>
    {data?.stored && <p className="note">저장된 실행 결과를 먼저 보여 드려요.</p>}
    {data?.dimension && <p>{data.dimension}개 숫자 중 앞 {data.head.length}개예요.</p>}
    {data?.head && <div className="vector-bars">{data.head.map((value,i)=><span key={i} title={`${i+1}: ${value}`} style={{height:`${Math.max(3,Math.abs(value)*90)}px`}}>{value.toFixed(2)}</span>)}</div>}
    {data?.text && <pre className="example-text">{data.text}</pre>}
    {rows.length > 0 && <ol className="example-rows">{rows.map((row,i)=>{
      const differs=other?.rows?.[i]?.chunk_id !== row.chunk_id || other?.rows?.[i]?.included !== row.included || other?.rows?.[i]?.text !== row.text;
      return <li key={row.chunk_id || i} className={`${row.included === false ? 'example-excluded' : ''} ${differs ? 'example-changed' : ''}`}>
        {data.cutoff != null && i===data.cutoff && <strong className="example-cutoff">이 아래는 버려져요</strong>}
        <strong>{row.rank ? `${row.rank}위` : `조각 ${i+1}`} {row.included === false ? ',  이 아래는 버려져요' : ''}</strong>
        <PdfSourceLinks source={row.chunk || row} />
        {row.score != null && <><Track pct={Math.max(0,row.score/max)*100}/><small>점수 {Number(row.score).toFixed(3)}</small></>}
        <p>{row.overlap_text && <mark aria-label="앞 조각과 겹치는 글">{row.overlap_text}</mark>}{(row.text || row.chunk?.text || '').slice(row.overlap_text?.length || 0,800)}</p>
        {row.reason && <small>{row.reason.startsWith('token_budget') ? '길이 한도를 넘어 빠졌어요.' : '개수 한도나 중복 때문에 빠졌어요.'}</small>}
      </li>;
    })}</ol>}
    {data?.rankings && <div className="example-rankings">{Object.entries(data.rankings).map(([name,ids])=><p key={name} className="small"><strong>{name==='dense' ? '뜻으로 찾은 순위' : '단어로 찾은 순위'}</strong> {ids.slice(0,10).map((item,i)=>`${i+1}위 ${item.label}`).join('  ')}</p>)}</div>}
  </section>;
}
export function OptionExamples({ stage, current, changed, workId, filename, source, sourceStage, indexVersion, question: suppliedQuestion='', aSelection, bSelection, experimentId, hideQuestion = false }) {
  const [question,setQuestion]=useState('');
  const [snapshot,setSnapshot]=useState(null);
  const [manual,setManual]=useState(null);
  const [consent,setConsent]=useState(false);
  const [weights,setWeights]=useState({dense_weight:1,bm25_weight:1});
  const body=useMemo(()=>({stage,current:current || {},changed:stage==='fusion' ? {...changed,...weights} : changed || current || {},
    work_id:workId || null,filename:filename || null,source:source || null,source_stage:sourceStage || null,index_version:indexVersion || null,
    question:question || suppliedQuestion,a_selection:aSelection || null,b_selection:bSelection || null,experiment_id:experimentId || null}),
    [stage,current,changed,workId,filename,source,sourceStage,indexVersion,question,suppliedQuestion,aSelection,bSelection,experimentId,weights]);
  const identity=JSON.stringify(body);
  const supported=supportsExample(body);
  useEffect(()=>{ setManual(null); setConsent(false); const timer=setTimeout(()=>setSnapshot(body),300); return ()=>clearTimeout(timer); },[identity]);
  const request=useAsync(signal=>api('/learning/examples',{method:'POST',body:snapshot,signal}),[JSON.stringify(snapshot)],{enabled:Boolean(snapshot) && supported && supportsExample(snapshot),keep:true});
  const manualRequest=useAsync(signal=>api('/learning/examples',{method:'POST',body:{...body,execute:true,confirm_cost:true},signal,sendKey:true}),[manual],{enabled:Boolean(manual) && supported,keep:false});
  const data=supported ? manualRequest.data || request.data : null;
  const busy=supported && (request.loading || manualRequest.loading || !snapshot || JSON.stringify(snapshot)!==identity);
  return <aside className="option-examples" aria-label="바꾸면 이렇게 돼요" aria-busy={busy}>
    <h3>바꾸면 이렇게 돼요</h3>
    {!hideQuestion && <Field label="예시 질문"><TextInput value={question || suppliedQuestion || data?.question || ''} onChange={event=>setQuestion(event.target.value)} maxLength={2000}/></Field>}
    {stage==='fusion' && <div className="actions">{['dense_weight','bm25_weight'].map(name=><Field key={name} label={name==='dense_weight' ? '뜻으로 찾기를 믿을 정도 (0~10)' : '단어로 찾기를 믿을 정도 (0~10)'}><TextInput type="number" min={0} max={10} step={.1} value={weights[name]} onChange={event=>setWeights({...weights,[name]:event.target.valueAsNumber || 0})}/></Field>)}<p className="note">가중치 효과를 여기서 비교해요. 저장할 가중치는 각 검색 역에서 바꿔 주세요.</p></div>}
    <p className="example-summary" role="status">{!supported ? '이 방식은 외부에서 분석한 결과를 가져와요. 먼저 분석 결과를 가져온 뒤 실행 결과에서 원문을 확인해 주세요.' : <>{settingChanges(current,changed ?? current).length || !data?.summary ? settingChangeStory(current,changed ?? current,{preview:true}) : ''} {data?.summary || '같은 문서의 대표 쪽을 준비하고 있어요.'}</>}</p>
    {data?.source && <p className="small faint">{data.source.filename}  PDF {data.source.page}쪽  표지와 목차를 피한 실제 문서 예시예요.</p>}
    <Status error={supported ? request.error || manualRequest.error : null}/>
    {data?.requires_execution && <div className="example-consent"><p>자동 갱신으로 외부 모델을 호출하지 않아요.</p>
      {(data.estimates?.length ? data.estimates : [null]).map((quote,i)=><p key={i}><CostNote quote={quote}/></p>)}
      <Checkbox checked={consent} onChange={event=>setConsent(event.target.checked)}>표시된 비용과 시간을 확인했어요.</Checkbox>
      <Button className="btn btn-primary" disabled={!consent} busy={manualRequest.loading} onClick={()=>setManual(Date.now())}>예시 실행</Button>
    </div>}
    <div className="example-scroll" tabIndex={0} aria-label="설정 전후 예시"><div className="example-pair"><Side label="지금 설정" data={data?.current} other={data?.changed}/><Side label="바꾼 설정" data={data?.changed} other={data?.current}/></div>
      {data?.diff?.some(line=>line.startsWith('+ ') || line.startsWith('- ')) && <section className="example-diff" aria-label="달라진 글"><h4>달라진 글</h4><pre>{data.diff.filter(line=>!line.startsWith('? ')).map((line,i)=><span key={i} className={line.startsWith('+ ') ? 'diff-added' : line.startsWith('- ') ? 'diff-removed' : undefined}>{line}{'\n'}</span>)}</pre></section>}
    </div>
  </aside>;
}
