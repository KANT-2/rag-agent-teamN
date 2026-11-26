import { MeaningMarker } from "./MeaningMarker.jsx";
import { meaningMarker } from "../lib/meaning-markers.js";
import { useEffect, useMemo, useRef, useState } from 'react';
import { Field, TextInput, Checkbox } from './form.jsx';
import { Button, LoadState, Status, Track } from './ui.jsx';
import { PdfSourceLinks } from './previews.jsx';
import { CostNote } from './OptionExamples.jsx';
import { api } from '../lib/api.js';
import { useAsync } from '../lib/hooks.js';
import { embeddingLocation } from '../lib/embedding-location.js';

export function MeaningMap({ data, selected, select }) {
  const svg=useRef(null);
  const points=data?.points || [];
  const all=[...points.map(point=>[point.x,point.y]),...(data?.query_point ? [data.query_point] : [])];
  const xs=all.map(point=>point[0]),ys=all.map(point=>point[1]);
  const minX=Math.min(0,...xs),maxX=Math.max(.001,...xs),minY=Math.min(0,...ys),maxY=Math.max(.001,...ys);
  const x=value=>30+(value-minX)/(maxX-minX)*540,y=value=>30+(value-minY)/(maxY-minY)*300;
  const groups=[...new Set(points.map(point=>point.document))];
  const move=(event,i)=>{
    if (['ArrowRight','ArrowDown','ArrowLeft','ArrowUp','Home','End'].includes(event.key)) {
      event.preventDefault(); const next=event.key==='Home' ? 0 : event.key==='End' ? points.length-1 : (i+(['ArrowRight','ArrowDown'].includes(event.key)?1:-1)+points.length)%points.length;
      select(next); requestAnimationFrame(()=>svg.current?.querySelector(`[data-position="${next}"]`)?.focus());
    } else if (event.key==='Enter' || event.key===' ') {event.preventDefault();select(i);}
  };
  return <div className="meaning-map" aria-label="뜻 지도">
    <svg ref={svg} viewBox="0 0 600 360" role="group" aria-label="조각의 뜻 지도, 방향키로 점을 골라요">
      {data?.query_point && data.neighbours.map(row=>{const point=points[row.position];return point && <line key={row.position} x1={x(data.query_point[0])} y1={y(data.query_point[1])} x2={x(point.x)} y2={y(point.y)} className="meaning-connection"/>;})}
      {points.map((point,i)=>{
        const group=groups.indexOf(point.document), marker=meaningMarker(group), cx=x(point.x),cy=y(point.y);
        const props={'data-position':i,role:'button',tabIndex:i===selected?0:-1,'aria-pressed':i===selected,'aria-label':`${point.document}, PDF ${point.pages?.join(', ')}쪽, 조각 ${i+1}`,onClick:()=>select(i),onKeyDown:event=>move(event,i),className:'meaning-point','data-document':point.document,'data-shape':marker.shape};
        return <g key={point.id}><MeaningMarker {...props} marker={marker} x={cx} y={cy} radius={i===selected?8:5}/></g>;
      })}
      {data?.query_point && <text x={x(data.query_point[0])} y={y(data.query_point[1])} className="meaning-query" role="img" aria-label="예시 질문 위치">★</text>}
    </svg>
    <ul className="meaning-legend">{groups.map((name,i)=><li key={name} data-document={name}><svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><MeaningMarker marker={meaningMarker(i)} x={10} y={10} radius={7}/></svg>{i+1}. {name}</li>)}</ul>
    <p className="note">2차원으로 줄인 그림이라 실제 거리와 조금 달라요. 가까운 이웃은 원래 숫자 전체로 계산해요.</p>
  </div>;
}
export function EmbeddingLearning(props) {
  const [selected,setSelected]=useState(0),[question,setQuestion]=useState(''),[query,setQuery]=useState('');
  const [word,setWord]=useState(''),[wordQuery,setWordQuery]=useState('');
  const [mapKey,setMapConfirm]=useState(null),[wordKey,setWordConfirm]=useState(null),[wordConsent,setWordConsent]=useState(false);
  const locationKey=JSON.stringify(embeddingLocation(props));
  const location=useMemo(()=>JSON.parse(locationKey),[locationKey]);
  const enabled=Boolean(location.index_version || (location.source_kind && location.record_id));
  const mapIdentity=JSON.stringify([location,query]),wordIdentity=JSON.stringify([location,wordQuery]);
  const mapConfirm=mapKey===mapIdentity,wordConfirm=wordKey===wordIdentity;
  const map=useAsync(async signal=>({...await api('/learning/map',{method:'POST',body:{...location,query,selected,confirm_cost:mapConfirm},signal,sendKey:mapConfirm}),locationKey}),[location,query,selected,mapConfirm],{enabled,keep:true});
  const terms=useAsync(async signal=>({...await api('/learning/words',{method:'POST',body:{...location,query:wordQuery,confirm_cost:wordConfirm},signal,sendKey:wordConfirm}),locationKey}),[location,wordQuery,wordConfirm],{enabled,keep:true});
  const data=map.data?.locationKey===locationKey ? map.data : null, point=data?.points?.[data.selected ?? selected] || data?.points?.[0];
  const words=terms.data?.locationKey===locationKey ? terms.data : null;
  useEffect(()=>{setSelected(0);setQuery('');setWordQuery('');setMapConfirm(false);setWordConfirm(false);},[location]);
  return <section className="embedding-learning" aria-label="검색용 변환을 눈으로 이해하기">
    <p className="small faint">벡터는 글의 뜻을 적은 숫자 좌표예요. 뜻이 비슷하면 지도에서 가까이 놓여요.</p>
    <div className="learning-notice">{data?.hash_notice ? <p className="notice">지금 모델은 의미를 담지 않는 시험용 해시 모델이에요. 글자가 겹치는 정도를 보여 주며, 동의어의 뜻을 이해하지는 못해요.</p> : <p>{enabled ? '점을 고르면 그 조각의 숫자와 원문이 오른쪽에 나와요.' : '검색용 변환을 끝내면 실제 조각과 숫자, 뜻 지도를 볼 수 있어요.'}</p>}
    </div>
    <div className="learning-scroll" aria-busy={map.loading || terms.loading}>
      <div className="learning-overview"><section className="learning-map-panel learning-card">
      <h4>문서 조각의 뜻 지도</h4><form className="actions" onSubmit={event=>{event.preventDefault();if(question.trim() && enabled){setMapConfirm(false);setQuery(question.trim());}}}><Field label="지도에 놓을 예시 질문"><TextInput value={question} onChange={event=>setQuestion(event.target.value)} maxLength={2000}/></Field>
        <Button type="submit" disabled={!question.trim() || !enabled}>질문 위치 보기</Button></form>{!question.trim() && <p className="note learning-empty-reason">지도에 놓을 질문을 적어 주세요.</p>}
      <div className="learning-map-feedback">
        <LoadState loading={enabled && map.loading} error={map.error} retry={map.reload}>실제 조각으로 뜻 지도를 만들고 있어요.</LoadState>
        {data?.requires_confirmation && <div className="example-consent"><CostNote quote={data.estimate}/><span className="sr-only">이 질문을 색인과 같은 모델로 한 번 변환해요.</span><Button className="btn btn-sm" onClick={()=>setMapConfirm(mapIdentity)}>비용 확인하고 질문 변환</Button></div>}
        {!map.loading && <p className="small faint">{data?.points ? `조각 ${data.total}개 중 ${data.sampled}개를 지도에 놓았어요.` : enabled ? '저장된 벡터를 불러오고 있어요.' : '변환 결과를 고르면 뜻 지도를 만들어요.'}</p>}
      </div>
      <MeaningMap data={data} selected={selected} select={value=>{setSelected(value);setQuery('');}}/>
</section>
      <section className="meaning-selection learning-card" aria-label="고른 조각 원문"><h4>글 한 조각을 숫자로 보면</h4>
        <div className="learning-vector-meta">{point ? <><strong>{point.document}</strong><PdfSourceLinks source={{source_file:point.document,pdf_pages:point.pages}}/></> : <p>지도에서 조각을 고르면 원문과 숫자를 볼 수 있어요.</p>}</div>
        <p className="learning-vector-caption">{data?.dimension ? `${data.dimension.toLocaleString('ko')}개의 숫자 중 앞 ${Math.min(12,data.head.length)}개예요.` : '앞 12개 숫자를 준비하고 있어요.'}</p>
        <div className="vector-bars" aria-label="벡터 앞 숫자" aria-busy={!point}>{(point ? data.head.slice(0,12) : Array(12).fill(null)).map((value,i)=><span key={i} data-vector-value={value ?? undefined} className={value==null?'vector-placeholder':''}><i aria-hidden="true" style={{height:`${value==null?60:Math.max(8,Math.min(90,Math.abs(value)*200))}px`}}/><small>{value==null?'…':value.toFixed(3)}</small></span>)}</div>
        <p className="note">막대는 실제 숫자와 부호를 보여 줘요. 지도에서는 이 숫자 전체로 가까운 조각을 찾아요.</p>
        <div className="learning-source-text">{point ? <><h4>선택한 조각 원문</h4><p>{point.text}</p></> : <div className="learning-skeleton" aria-label="원문 준비 중"><span/><span/><span/></div>}</div>
      </section>
      </div>
      <div className="learning-explore">      <section className="nearby-words learning-card" aria-label="가까운 단어"><h4>가까운 단어 찾기</h4><p>매뉴얼의 내용어와 복합 용어를 같은 변환 모델로 비교해요. 등급은 다른 단어들보다 얼마나 가까운지와 실제 유사도를 함께 봐요. 숫자가 낮으면 뜻이 멀 수 있어요. 단어 칩을 눌러 이어서 탐색해 보세요.</p>
        <form className="actions" onSubmit={event=>{event.preventDefault();if(word.trim() && enabled){setWordConfirm(false);setWordQuery(word.trim());}}}><Field label="뜻이 가까운 단어 찾기"><TextInput placeholder="토너를 넣어 보세요" value={word} onChange={event=>setWord(event.target.value)} maxLength={100}/></Field><Button type="submit" disabled={!enabled || !word.trim()}>가까운 단어 보기</Button></form>{!word.trim() && <p className="note learning-empty-reason">먼저 찾을 단어를 적거나 예시 단어를 골라 주세요.</p>}
        <div className="word-chips" aria-label="예시 단어">{['토너','용지 걸림','무선 LAN','팩스'].map(example=><Button key={example} className="btn btn-sm" disabled={!enabled} onClick={()=>{setWord(example);setWordQuery(example);setWordConfirm(false);}}>{example}</Button>)}</div>
        <div className="learning-word-count" role="status">{!enabled ? '변환 결과를 고르면 매뉴얼의 단어를 보여 드려요.' : terms.error ? '단어를 고르지 못했어요. 아래에서 다시 시도해 주세요.' : !words ? <><span className="loading-skeleton" aria-hidden="true"/> 단어를 고르는 중이에요.</> : `실제 문서에서 ${words.count}개를 골랐어요. 저장된 계산이 있으면 다시 써요.`}</div>
        <div className="learning-word-results">
          <LoadState error={terms.error} retry={terms.reload}/>
          {words?.requires_confirmation ? <div className="example-consent"><p>단어 {words.count}개를 변환해요.</p><CostNote quote={words.estimate}/><Checkbox checked={wordConsent} onChange={event=>setWordConsent(event.target.checked)}>예상 비용을 확인했어요.</Checkbox><Button disabled={!wordConsent} busy={terms.loading} onClick={()=>setWordConfirm(wordIdentity)}>단어 변환 실행</Button></div>
            : <div className="word-chips word-neighbours">{words?.neighbours?.map(row=><Button key={row.word} className="btn btn-sm" onClick={()=>{setWord(row.word);setWordQuery(row.word);setWordConfirm(false);}}>{row.word} <small>{row.grade} · 다른 후보보다 가까움 {row.percentile.toFixed(1)}% · 코사인 {row.similarity.toFixed(3)}</small></Button>)}{!words && enabled && <p className="note">뜻이 가까운 단어가 이 자리에 나와요.</p>}</div>}
        </div>
        <div className="manual-terms"><p className="small faint">매뉴얼에 나온 단어</p><div className="word-chips">{words?.terms?.map(term=><Button key={term} className="btn btn-sm" onClick={()=>{setWord(term);setWordQuery(term);setWordConfirm(false);}}>{term}</Button>)}</div></div>
      </section>
      <section className="learning-neighbours learning-card" aria-label="가까운 이웃"><h4>지도 표본에서 가까운 이웃 다섯 개</h4><p className="note">지도에 놓은 표본 안에서 비교해요. 등급과 막대는 다른 조각들보다 얼마나 가까운지 보여 줘요. 코사인은 원래 숫자 전체로 계산한 참고값이에요.</p><ol className="rows">{data?.neighbours?.map(row=>{const item=row;return <li key={row.position}><Button className="btn btn-sm" onClick={()=>{setSelected(row.position);setQuery('');}}>{row.grade} · 조각 {row.position+1}</Button><Track pct={row.percentile}/><small>다른 후보보다 가까움 {row.percentile.toFixed(1)}% · 코사인 {row.similarity.toFixed(3)}</small><p>{item.text?.slice(0,180)}</p><PdfSourceLinks source={{source_file:item.document,pdf_pages:item.pages}}/></li>;})}</ol></section>
      </div><section className="learning-difference" aria-label="뜻으로 찾기와 단어로 찾기 차이"><h4>뜻으로 찾기와 단어로 찾기는 어떻게 다를까요?</h4>
        {data?.difference ? <><p>{data.difference.direction==='dense'?'뜻으로 찾기':'단어로 찾기'}에서만 앞의 다섯 조각에 든 예시예요. {data.difference.message}</p><p>질문: {query}</p><p>{data.difference.point.text}</p><p>겹치는 단어: {data.difference.overlap.join(', ') || '없어요'}</p></> : <p>질문 위치를 보면 두 방법에서 순위가 달라진 실제 조각을 골라 보여 드려요. 두 목록이 같으면 차이를 지어내지 않아요.</p>}
      </section>
    </div>
  </section>;
}
