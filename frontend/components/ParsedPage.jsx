import { TextInput } from "./form.jsx";
import { FriendlyError } from "./FriendlyError.jsx";
import { useState } from 'react';
import { api } from '../lib/api.js';
import { useAsync, useReplayContent } from '../lib/hooks.js';
import { Button, Empty, LoadState, Loading, TabBar } from "./ui.jsx";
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

function PdfPreview({ src, sourceFile, page, zoom }) {
  const [status, setStatus] = useState("loading");
  const [retry, setRetry] = useState(0);
  function retryImage() {
    setStatus("loading");
    setRetry(n => n + 1);
  }
  return <div className="source-pdf-image reader-scroll" aria-busy={status === "loading"}>
    {status === "error" ? <FriendlyError>
      <strong>PDF {page}쪽 미리보기를 불러오지 못했습니다.</strong>
      <p>실제 PDF 파일을 새 탭에서 열거나 미리보기를 다시 불러올 수 있습니다.</p>
      <Button onClick={retryImage}>미리보기 다시 불러오기</Button>
    </FriendlyError> : <>
      {status === "loading" && <Loading>PDF {page}쪽을 불러오는 중입니다.</Loading>}
      <img src={`${src}&page=${page}&retry=${retry}`} data-zoom={zoom} alt={`${sourceFile} 원본 PDF ${page}쪽`}
        onLoad={() => setStatus("ready")} onError={() => setStatus("error")}/>
    </>}
  </div>;
}

export function SourceDocument({ id, sourceFile, pages = [], originalDocuments, highlight,
  selectedPage, onPageChange, pageCount, initialMode = "pdf", mode: selectedMode, onModeChange,
  showModeTabs = true }) {
  const candidates = [...new Set(pages.filter(n => Number.isInteger(n) && n > 0))].sort((a, b) => a - b);
  const [localPage, setLocalPage] = useState(candidates[0] || 1);
  const [localMode, setLocalMode] = useState(initialMode), [zoom, setZoom] = useState(100);
  const mode = selectedMode || localMode;
  const fallback = useAsync(signal => api(`/replays/${id}/view`, { signal }), [id], {
    enabled: originalDocuments == null, keep: false,
  });
  const values = originalDocuments ?? fallback.data?.original_document_details ?? fallback.data?.original_documents;
  const original = normalizeOriginalDocuments(values, id).find(doc => doc.source_file === sourceFile);
  const requestedPage = selectedPage ?? localPage;
  const page = Math.min(requestedPage, pageCount || original?.pages || requestedPage);
  const parsed = useReplayContent(id, "documents", { document: sourceFile, pdf_page: page }, {
    enabled: mode === "parsed" || (original?.available && !original.pages && !pageCount),
  });
  const maxPage = pageCount || original?.pages || parsed.data?.pdf_pages_max || Math.max(page, ...candidates, 1);
  const choosePage = value => (onPageChange || setLocalPage)(Math.max(1, Math.min(maxPage, Math.trunc(Number(value) || 1))));

  return <section className="source-document original-pdf-reader">
    <header>
      <div><span className="eyebrow">원본 PDF</span><strong>{sourceFile}</strong></div>
      <div className="source-page-controls">
        <Button size="small" disabled={page <= 1} onClick={() => choosePage(page - 1)} aria-label="원문 이전 페이지">이전</Button>
        <label><span className="pdf-page-unit">PDF</span> <TextInput aria-label="대조 원문 PDF 페이지" type="number" min="1" max={maxPage} value={page}
          onChange={event => choosePage(event.target.value)}/> <span>/ {maxPage}쪽</span></label>
        <Button size="small" disabled={page >= maxPage} onClick={() => choosePage(page + 1)} aria-label="원문 다음 페이지">다음</Button>
      </div>
    </header>
    {candidates.length > 1 && <div className="original-page-shortcuts" aria-label="이 청크의 원본 페이지">
      <span>청크에 포함된 쪽</span>
      {candidates.map(n => <Button size="small" key={n} aria-pressed={page === n} onClick={() => choosePage(n)}>{n}쪽</Button>)}
    </div>}
    {showModeTabs && <TabBar label="원문 보기" value={mode} onChange={onModeChange || setLocalMode}
      options={[["pdf", "원본 PDF"], ["parsed", "파싱 원문"]]}/>}
    {mode === "parsed" ? <>
      <LoadState {...parsed} retry={parsed.reload}>파싱 원문을 읽는 중입니다.</LoadState>
      {parsed.data && <div className="source-page reader-scroll">{parsed.data.item?.pdf_page
        ? <ParsedBlocks item={parsed.data.item} highlight={highlight}/>
        : <p className="proof-caption">PDF {page}쪽의 파싱 결과는 이 기록에 없습니다. 원본 PDF에서 실제 내용을 확인할 수 있습니다.</p>}
      </div>}
    </> : <>
      <LoadState {...fallback} retry={fallback.reload}>원본 문서를 확인하는 중입니다.</LoadState>
      {original?.available && <>
        <div className="original-zoom-controls"><span>보기 크기 {zoom}%</span>
          <Button size="small" aria-label="원본 PDF 축소" disabled={zoom <= 100} onClick={() => setZoom(zoom - 50)}>축소</Button>
          <Button size="small" aria-label="원본 PDF 확대" disabled={zoom >= 300} onClick={() => setZoom(zoom + 50)}>확대</Button>
        </div>
        <PdfPreview key={sourceFile + page} src={original.page_image_url} sourceFile={sourceFile} page={page} zoom={zoom}/>
      </>}
      {values && !original?.available && <Empty><strong>이 기록의 원본 PDF를 확인할 수 없습니다.</strong>
        <p>{original?.reason || "공유된 기록에 원본 문서의 출처 정보가 없습니다."}</p></Empty>}
    </>}
    {original?.url && <a className="source-external-link original-file-link" href={`${original.url}#page=${page}`}
      target="_blank" rel="noreferrer">원본 PDF 새 탭으로 열기 · {page}쪽</a>}
  </section>;
}
