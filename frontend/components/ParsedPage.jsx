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

export function normalizeOriginalDocuments(values,id){
 return (values||[]).map(item=>typeof item==='string'?{source_file:item,available:true,pages:null,url:`/api/replays/${id}/original?document=${encodeURIComponent(item)}`,page_image_url:`/api/replays/${id}/page-image?document=${encodeURIComponent(item)}`}:item);
}

export function useWideDocumentLayout(){
 const [wide,setWide]=useState(()=>matchMedia('(min-width:1001px)').matches);
 useEffect(()=>{const media=matchMedia('(min-width:1001px)'),change=()=>setWide(media.matches);media.addEventListener('change',change);return()=>media.removeEventListener('change',change);},[]);
 return wide;
}

export function SourceDocument({id,sourceFile,pages=[],highlight='',initialMode='pdf',originalDocuments,selectedPage,onPageChange,active=true,showModeTabs=true,showPageControls=true,forcedMode}) {
 const candidates=[...new Set(pages.filter(n=>Number.isInteger(n)&&n>0))].sort((a,b)=>a-b);
 const [localPage,setLocalPage]=useState(candidates[0]||1),[localMode,setLocalMode]=useState(initialMode),[imageFailed,setImageFailed]=useState(false),[imageLoading,setImageLoading]=useState(true),[retry,setRetry]=useState(0),[zoom,setZoom]=useState(100);
 const page=selectedPage??localPage,mode=forcedMode||localMode;
 const fallback=useAsync(signal=>api(`/replays/${id}/view`,{signal}),[id],{enabled:active&&originalDocuments==null,keep:false});
 const values=originalDocuments??fallback.data?.original_document_details??fallback.data?.original_documents;
 const originals=values?normalizeOriginalDocuments(values,id):undefined;
 const original=originals?.find?.(item=>item.source_file===sourceFile);
 const parsed=useAsync(signal=>api(`/replays/${id}/content`,{signal,query:{view:'documents',document:sourceFile,pdf_page:page}}),[id,sourceFile,page,mode],{enabled:active&&(mode==='parsed'||(original?.available&&!original.pages)),keep:false});
 const maxPage=original?.pages||parsed.data?.pdf_pages_max||Math.max(...candidates,1);
 const choosePage=value=>{const next=Math.max(1,Math.min(maxPage,Math.trunc(Number(value)||1)));if(onPageChange)onPageChange(next);else setLocalPage(next);};
 useEffect(()=>{setImageFailed(false);setImageLoading(true);},[id,sourceFile,page,retry]);
 const imageUrl=original?.page_image_url?`${original.page_image_url}&page=${page}&retry=${retry}`:null;
 const openUrl=original?.url?`${original.url}#page=${page}`:null;
 return <section className="source-document original-pdf-reader"><header><div><span className="eyebrow">원본 PDF</span><strong>{sourceFile}</strong></div>{showPageControls&&<div className="source-page-controls"><Button className="btn btn-sm" disabled={page<=1} onClick={()=>choosePage(page-1)} aria-label="원문 이전 페이지">이전</Button><label>PDF <input aria-label="대조 원문 PDF 페이지" type="number" min="1" max={maxPage} value={page} onChange={e=>choosePage(e.target.value)}/> <span>/ {original?.pages||maxPage}쪽</span></label><Button className="btn btn-sm" disabled={page>=maxPage} onClick={()=>choosePage(page+1)} aria-label="원문 다음 페이지">다음</Button></div>}</header>
 {candidates.length>1&&<div className="original-page-shortcuts" aria-label="이 청크의 원본 페이지"><span>청크에 포함된 쪽</span>{candidates.map(n=><button type="button" key={n} aria-pressed={page===n} onClick={()=>choosePage(n)}>{n}쪽</button>)}</div>}
 {showModeTabs&&<div className="reader-tabs"><button type="button" aria-pressed={mode==='pdf'} onClick={()=>setLocalMode('pdf')}>원본 PDF</button><button type="button" aria-pressed={mode==='parsed'} onClick={()=>setLocalMode('parsed')}>파싱 원문</button></div>}
 {mode==='parsed'?<><LoadState loading={parsed.loading} error={parsed.error} retry={parsed.reload}>파싱 원문을 읽는 중입니다.</LoadState>{parsed.data&&<div className="source-page reader-scroll">{parsed.data.item?.pdf_page?<ParsedBlocks item={parsed.data.item} highlight={highlight}/>:<p className="proof-caption">PDF {page}쪽의 파싱 결과는 이 기록에 없습니다. 원본 PDF에서 실제 내용을 확인할 수 있습니다.</p>}</div>}</>:<>
 <LoadState loading={fallback.loading&&originalDocuments==null} error={fallback.error} retry={fallback.reload}>원본 문서를 확인하는 중입니다.</LoadState>
 {original?.available&&active?<><div className="original-zoom-controls"><span>보기 크기 {zoom}%</span><Button className="btn btn-sm" aria-label="원본 PDF 축소" disabled={zoom<=100} onClick={()=>setZoom(n=>Math.max(100,n-50))}>축소</Button><Button className="btn btn-sm" aria-label="원본 PDF 확대" disabled={zoom>=300} onClick={()=>setZoom(n=>Math.min(300,n+50))}>확대</Button></div><div className="source-pdf-image reader-scroll" aria-busy={imageLoading&&!imageFailed}>{imageFailed?<div className="original-unavailable"><strong>PDF {page}쪽 미리보기를 불러오지 못했습니다.</strong><p>실제 PDF 파일을 새 탭에서 열거나 미리보기를 다시 불러올 수 있습니다.</p><Button onClick={()=>setRetry(n=>n+1)}>미리보기 다시 불러오기</Button></div>:<>{imageLoading&&<p className="original-image-loading" role="status">PDF {page}쪽을 불러오는 중입니다.</p>}<img key={imageUrl} onLoad={()=>setImageLoading(false)} onError={()=>{setImageFailed(true);setImageLoading(false);}} alt={`${sourceFile} 원본 PDF ${page}쪽`} style={{width:`${zoom}%`,maxWidth:'none'}} src={imageUrl}/></>}</div></>:originals&&!original?.available?<div className="original-unavailable"><strong>이 기록의 원본 PDF를 확인할 수 없습니다.</strong><p>{original?.reason||'공유된 기록에 원본 문서의 출처 정보가 없습니다.'}</p></div>:null}
 </>}
 {openUrl&&<a className="source-external-link original-file-link" href={openUrl} target="_blank" rel="noreferrer">원본 PDF 새 탭으로 열기 · {page}쪽</a>}
 </section>;
}

export function SourceComparison({id,sourceFile,pages=[],highlight,children,label='청크',originalDocuments}) {
 const [view,setView]=useState('result'),wide=useWideDocumentLayout();
 if(!sourceFile)return <div className="source-comparison">{children}<p className="proof-caption">이 파일에는 원문 연결 정보가 없습니다.</p></div>;
 return <div className="source-comparison original-source-comparison"><div className="comparison-mobile-tabs reader-tabs"><button type="button" aria-pressed={view==='result'} onClick={()=>setView('result')}>{label}</button><button type="button" aria-pressed={view==='pdf'} onClick={()=>setView('pdf')}>원본 PDF</button><button type="button" aria-pressed={view==='parsed'} onClick={()=>setView('parsed')}>파싱 원문</button></div><div className={`source-comparison-columns mobile-${view==='result'?'result':'source'}`}><div className="comparison-result">{children}</div><div className="comparison-original"><SourceDocument key={sourceFile+'-'+pages?.join(',')} id={id} sourceFile={sourceFile} pages={pages} highlight={highlight} originalDocuments={originalDocuments} active={wide||view!=='result'} showModeTabs={wide} forcedMode={wide?undefined:view==='parsed'?'parsed':'pdf'}/></div></div></div>;
}
