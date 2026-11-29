import { chunkHref } from "../lib/router.js";
import { Button, Empty, TabBar, Table, Track } from "./ui.jsx";
import {useLayoutEffect,useRef,useState} from 'react';
import {ProcessingFlow} from './EvidenceCharts.jsx';
import {SourceDocument,normalizeOriginalDocuments} from './ParsedPage.jsx';
import {SettingsInspector} from './SettingsInspector.jsx';
import {DocumentText,StructuredData} from './ResultData.jsx';

const levels={group:'근거 묶음',window:'겹침 구간',chunk:'검색 청크'};
function Facts({rows}){return <dl className="stage-facts">{rows.filter(r=>r[1]!=null).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{typeof value==='number'?value.toLocaleString('ko'):value}</dd></div>)}</dl>;}
function SearchOutput({rows,id,initialChunk}){
 const holder=useRef(null);
 const [selected,setSelected]=useState(()=>Math.max(0,rows.findIndex(r=>r.chunk_id===initialChunk)));
 useLayoutEffect(()=>{
   if(!initialChunk) return;
   const viewport=holder.current?.querySelector(".stage-rank-table"),row=viewport?.querySelector(".is-selected");
   if(viewport && row) viewport.scrollTop+=row.getBoundingClientRect().top-viewport.getBoundingClientRect().top-viewport.clientHeight/2;
 },[initialChunk]);
 const source=rows[Math.min(selected,rows.length-1)];
 return <div ref={holder} className="stage-search-output"><Table className="analysis-table" scrollClassName="stage-rank-table"><thead><tr><th className="num">순위</th><th>문서 · 페이지</th><th className="num">점수</th></tr></thead><tbody>{rows.map((r,i)=><tr key={i} className={i===selected?'is-selected':''}><td className="num"><button type="button" className="rank-choice" onClick={()=>setSelected(i)} aria-label={`${r.rank||i+1}위 검색 근거 보기`}>{r.rank||i+1}</button></td><td>{r.source_file||'청크 출처 확인'} · {(r.pdf_pages||[r.pdf_page]).filter(Boolean).join(', ')}쪽{r.reason && <small className="stage-exclusion-reason">{r.reason}</small>}</td><td className="num">{r.score==null?'—':Number(r.score).toFixed(4)}</td></tr>)}</tbody></Table>{source&&<div className="stage-search-preview"><strong>{source.rank||selected+1}위 · 점수 {source.score==null?"미기록":Number(source.score).toFixed(4)}</strong>{source.reason && <p className="proof-caption">제외 사유 · {source.reason}</p>}<DocumentText text={source.text||source.search_text||'본문은 연결된 청크에서 확인할 수 있습니다.'}/><a className="text-action" href={chunkHref(id,source.chunk_id||source.source_id||source.source,source.pdf_pages?.[0]||source.pdf_page)}>이 청크를 실제 문서와 비교 →</a></div>}</div>;
}
function StageResultGroups({value,id,identity,initialChunk,initialGroup}){
 const keys=['results','records','context','hits','included','excluded','request'].filter(k=>Object.hasOwn(value,k));
 const [active,setActive]=useState(keys.includes(initialGroup)?initialGroup:keys[0]);
 const current=keys.includes(active)?active:keys[0],data=value[current];
 const label={results:'검색 결과',records:'검색 근거',context:'최종 문맥',hits:'검색 결과',included:'포함한 근거',excluded:'제외한 근거',request:'검색 요청'};
 const scalar=Object.fromEntries(Object.entries(value).filter(([,v])=>v!=null&&typeof v!=='object'));
 return <div>{Object.keys(scalar).length>0&&<StructuredData data={scalar}/>}<TabBar label="단계 결과" value={current} onChange={setActive}
    options={keys.map(k => [k, label[k] + (Array.isArray(value[k]) ? ` · ${value[k].length}개` : '')])}/>{Array.isArray(data)&&!data.length?<Empty>이 항목에 저장된 근거가 없습니다.</Empty>:Array.isArray(data)&&data.some(r=>r.chunk_id||r.source_file)?<SearchOutput key={identity+'-'+current} rows={data} id={id} initialChunk={initialChunk}/>:<StructuredData data={data} primary/>}</div>;
}
export function StageEvidence({row,tab,id,info={},initialChunk,initialGroup}){
 const stage=row.stage||'',input=row.input||{},output=row.output||{},value=row[tab];
 const offline=!!stage;
 if(tab==='config'){
  if(!value)return <Empty>이 단계에는 별도 설정이 기록되어 있지 않습니다.</Empty>;
  if(value.parse||value.indexes)return <SettingsInspector config={value} initial={/pars/.test(stage)?'parse':/embedd|vector/.test(stage)?'indexes':/index_text/.test(stage)?'chunking':'parse'}/>;
  return <div className="actual-stage-settings"><h4>{({dense:'벡터 검색',bm25:'키워드 검색',rrf:'검색 순위 결합',expand_evidence_groups:'근거 묶음 확장'}[value.op||row.operator])||value.op||row.operator||'실행에 사용한 설정'}</h4><StructuredData data={Object.fromEntries(Object.entries(value.params||value).filter(([key])=>!['content_ref','content','op'].includes(key)))}/></div>;
 }
 if(stage==='build_index')return tab==='input'?<div><h4>입력 문서</h4><div className="stage-document-cards">{(input.pdfs||[]).map(file=>{const stats=info.document_stats?.find(d=>d.source_file===file),original=normalizeOriginalDocuments(info.original_document_details??info.original_documents,id).find(d=>d.source_file===file);if(!original?.available)return <Empty key={file}><strong>{file}</strong><p>{original?.reason||'이 기록의 원본 PDF를 확인할 출처 정보가 없습니다.'}</p></Empty>;return <a key={file} href={`/api/replays/${id}/original?document=${encodeURIComponent(file)}`} target="_blank" rel="noreferrer"><span className="document-file-icon" aria-hidden="true">PDF</span><div><strong>{file}</strong><span>{stats?.pages?`${stats.pages}쪽`: '원본 문서'} · 원본 열기 ↗</span></div></a>;})}</div><Facts rows={[["파싱 방식",info.config?.parse?.op],["기본 파서",info.config?.parse?.params?.base_parser]]}/></div>:<div><ProcessingFlow id={id} summary={info.processing_summary}/><Facts rows={[["원래 실행의 색인 캐시",output.index_cache==='bypass'?'우회':output.index_cache],["재생성 여부",output.rebuilt?'재생성':'재생성하지 않음']]}/><h4>청크 계층별 산출물</h4><div className="level-distribution">{Object.entries(output.levels||{}).map(([level,n])=><div key={level}><span>{levels[level]||level}</span><Track value={n} max={Math.max(...Object.values(output.levels))}/><strong>{n.toLocaleString('ko')}</strong></div>)}</div></div>;
 if(stage==='pdf_parsing'){
  const document=output.document||{},file=input.pdf||document.source_file,stats=info.document_stats?.find(d=>d.source_file===file);
  return <div><Facts rows={[["문서",file],["페이지",document.page_count||stats?.pages],["의미 블록",stats?.blocks],["표 행",stats?.tables]]}/><SourceDocument key={file+'-'+tab} id={id} sourceFile={file} pages={[1]} initialMode={tab==='input'?'pdf':'parsed'} originalDocuments={info.original_document_details??info.original_documents}/></div>;
 }
 if(stage==='index_text')return tab==='input'?<Facts rows={[["대상 인덱스",input.index],["청크 계층",levels[input.level]||input.level],["색인 본문 수",input.n]]}/>:<div><h4>기록된 검색 본문 예시</h4>{(output.examples||[]).map((sample,i)=><article className="index-text-sample" key={i}><span className="eyebrow">예시 {i+1}</span><DocumentText text={sample.text}/><a className="text-action" href={chunkHref(id,sample.chunk_id)}>전체 청크와 실제 문서 비교 →</a></article>)}</div>;
 if(stage==='embedding')return <div><div className="embedding-shape" role="img" aria-label={`${output.n||input.n_chunks}개 벡터, ${output.dim||info.processing_summary?.dim}차원`}><div><strong>{(output.n||input.n_chunks)?.toLocaleString('ko')}</strong><span>청크</span></div><span>→</span><div className="matrix-symbol" aria-hidden="true">▦</div><div><strong>{(output.dim||info.processing_summary?.dim)?.toLocaleString('ko')}</strong><span>차원</span></div></div><Facts rows={[["모델",output.model],["기존 벡터 재사용",output.reused_vectors==null?null:output.reused_vectors?'재사용':'새로 생성']]}/><Button href={`/records?id=${id}&tab=vectors`}>실제 벡터·임베딩 입력·원문 비교</Button></div>;
 if(stage==='vector_indexing')return <div><div className="embedding-shape"><div><strong>{input.n?.toLocaleString('ko')}</strong><span>입력 벡터</span></div><span>→</span><div><strong>{output.points?.toLocaleString('ko')}</strong><span>등록된 벡터</span></div></div><p className="proof-caption">이 실행 당시의 벡터 DB 등록 결과입니다.</p><Facts rows={[["인덱스",Array.isArray(output.indexes)?output.indexes.join(', '):Object.entries(output.indexes||{}).map(([name,n])=>`${name} · ${n}개`).join(', ')]]}/><Button href={`/records?id=${id}&tab=vectors`}>문서와 연결된 벡터 확인</Button></div>;
 if(value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).some(k=>['results','records','context','hits','included','excluded','request'].includes(k)))return <StageResultGroups key={row.question_id+'-'+tab} value={value} id={id} initialChunk={initialChunk} initialGroup={initialGroup} identity={row.question_id+'-'+tab}/>;
 if(value&&typeof value==='object'&&!Object.keys(value).length)return <Empty>이 단계의 상세 {tab==='input'?'입력':'출력'}은 기록되어 있지 않습니다. 다른 단계의 저장된 결과를 확인할 수 있습니다.</Empty>;
 const results=Array.isArray(value?.results)?value.results:Array.isArray(value?.records)?value.records:Array.isArray(value?.context)?value.context:Array.isArray(value?.hits)?value.hits:Array.isArray(value)?value:null;
 if(results?.length&&results.some(r=>r.chunk_id||r.source_file))return <SearchOutput key={row.question_id+'-'+tab} rows={results} id={id} initialChunk={initialChunk}/>;
 return <StructuredData data={value} primary/>;
}
