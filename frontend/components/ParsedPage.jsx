import { useEffect, useState } from 'react';
import { api } from '../lib/api.js';
import { useAsync } from '../lib/hooks.js';
import { Button, LoadState } from './ui.jsx';
import { DocumentText } from './ResultData.jsx';

const blockLabel={paragraph:'본문',heading:'제목',table_row:'표',procedure:'절차',warning:'주의',figure:'그림 설명',error:'파싱 확인 필요'};
export function ParsedBlocks({item,highlight=''}) {
 const blocks=item?.blocks||[];
 if(!blocks.length)return <DocumentText text={item?.text||'추출된 본문이 없는 페이지입니다.'}/>;
 const grouped=[];
 for(let i=0;i<blocks.length;i++){
  const block=blocks[i];
  if(block.kind==='table_row'){
   const rows=[block];while(i+1<blocks.length&&blocks[i+1].kind==='table_row'&&blocks[i+1].group_id===block.group_id)rows.push(blocks[++i]);
   grouped.push({kind:'table',rows});
  } else grouped.push(block);
 }
 return <div className="parsed-blocks">{grouped.map((block,i)=>{
  if(block.kind==='table')return <section key={i} className="parsed-table-group"><span className="block-type">표 · {block.rows.length}행</span><div className="parsed-table-rows">{block.rows.map((r,j)=><div key={j} className="parsed-table-row"><DocumentText text={r.text}/>{r.conditions?.length>0&&<p className="block-condition">적용 조건: {r.conditions.join(' · ')}</p>}</div>)}</div></section>;
  const marked=highlight&&block.text?.includes(highlight);
  return <section key={i} className={`parsed-block parsed-${block.kind} ${marked?'is-source-match':''}`}>
   {block.kind==='heading'?<h3>{block.text.replace(/^#{1,6}\s*/,'')}</h3>:<>{['warning','figure','procedure'].includes(block.kind)&&<span className="block-type">{blockLabel[block.kind]}</span>}<DocumentText text={block.text}/></>}
   {block.conditions?.length>0&&<p className="block-condition">적용 조건: {block.conditions.join(' · ')}</p>}
  </section>;
 })}</div>;
}

export function SourceDocument({id,sourceFile,pages=[],highlight='',initialMode='parsed'}) {
 const [page,setPage]=useState(pages[0]||1),[mode,setMode]=useState(initialMode),[imageFailed,setImageFailed]=useState(false);
 useEffect(()=>setImageFailed(false),[id,sourceFile,page]);
 const data=useAsync(signal=>api(`/replays/${id}/content`,{signal,query:{view:'documents',document:sourceFile,pdf_page:page}}),[id,sourceFile,page],{keep:false});
 const result=data.data,maxPage=result?.pdf_pages_max||result?.pages||9999;
 return <section className="source-document"><header><div><span className="eyebrow">실제 문서</span><strong>{sourceFile}</strong></div><div className="source-page-controls"><Button className="btn btn-sm" disabled={page<=1} onClick={()=>setPage(page-1)} aria-label="원문 이전 페이지">←</Button><label>PDF <input aria-label="대조 원문 PDF 페이지" type="number" min="1" max={maxPage} value={page} onChange={e=>setPage(Math.min(maxPage,Math.max(1,Number(e.target.value)||1)))}/>쪽</label><Button className="btn btn-sm" disabled={page>=maxPage} onClick={()=>setPage(page+1)} aria-label="원문 다음 페이지">→</Button></div></header>
 <div className="reader-tabs"><button type="button" aria-pressed={mode==='parsed'} onClick={()=>setMode('parsed')}>파싱 원문</button><button type="button" aria-pressed={mode==='pdf'} onClick={()=>setMode('pdf')}>원본 PDF</button></div>
 <LoadState loading={data.loading} error={data.error} retry={data.reload}>원문 페이지를 읽는 중입니다.</LoadState>
 {mode==='pdf'?<div className="source-pdf-image reader-scroll">{imageFailed?<p className="proof-caption">이 페이지의 원본 PDF를 불러오지 못했습니다. 아래 원본 열기 링크에서 문서를 확인할 수 있습니다.</p>:<img onError={()=>setImageFailed(true)} alt={`${sourceFile} 원본 PDF ${page}쪽`} src={`/api/replays/${id}/page-image?document=${encodeURIComponent(sourceFile)}&page=${page}`}/>}</div>:result&&<div className="source-page reader-scroll"><ParsedBlocks item={result.item} highlight={highlight}/></div>}
 <a className="source-external-link" href={`/api/replays/${id}/original?document=${encodeURIComponent(sourceFile)}#page=${page}`} target="_blank" rel="noreferrer">원본 PDF를 별도 창으로 열기 ↗</a></section>;
}

export function SourceComparison({id,sourceFile,pages,highlight,children,label='청크'}) {
 const [view,setView]=useState('result');
 if(!sourceFile)return <div className="source-comparison">{children}<p className="proof-caption">이 파일에는 원문 연결 정보가 없습니다.</p></div>;
 return <div className="source-comparison"><div className="comparison-mobile-tabs reader-tabs"><button type="button" aria-pressed={view==='result'} onClick={()=>setView('result')}>{label}</button><button type="button" aria-pressed={view==='source'} onClick={()=>setView('source')}>실제 문서와 비교</button></div><div className={`source-comparison-columns mobile-${view}`}><div className="comparison-result">{children}</div><div className="comparison-original"><SourceDocument key={sourceFile+'-'+pages?.join(',')} id={id} sourceFile={sourceFile} pages={pages} highlight={highlight}/></div></div></div>;
}
