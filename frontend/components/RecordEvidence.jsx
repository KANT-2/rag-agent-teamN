import { useEffect, useState } from "react";
import { api } from "../lib/api.js";
import { useAsync } from "../lib/hooks.js";
import { setRouteParams } from "../lib/router.js";
import { sizeLabel } from "../lib/format.js";
import { Button, Empty, LoadState, Tag } from "./ui.jsx";
import { Field, Select, TextInput } from "./form.jsx";
import { DocumentText, ExpandableText, PipelineView, StructuredData } from "./ResultData.jsx";

const PAGE = 20;
const revealReader = selector => {if(matchMedia('(max-width:760px)').matches)requestAnimationFrame(()=>document.querySelector(selector)?.scrollIntoView({block:'start',behavior:'smooth'}));};
const levelLabel = value => ({group:'근거 묶음',window:'겹침을 포함한 구간',chunk:'검색 청크'}[value] || value);
const STAGES = {build_index:"문서 처리 전체",index_text:"검색용 본문 구성",vector_indexing:"벡터 DB 등록","retrieve.dense":"벡터 검색","retrieve.bm25":"키워드 검색",document_processing:"문서 전처리",query_processing:"질문 전처리",query_embedding:"질문 임베딩",dense_retrieval:"벡터 검색",bm25_retrieval:"키워드 검색",rrf_fusion:"검색 결과 결합",reranking:"리랭킹",context_assembly:"답변 근거 선택",prompt_construction:"프롬프트 구성",llm_generation:"답변 생성",citation_validation:"출처 검증",rag_pipeline:"전체 파이프라인",parse:"문서 파싱",chunking:"청킹",embedding:"임베딩",pdf_parsing:"문서 파싱"};
export const stageLabel = path => {const name=path.replace(/^.*\//,"").replace(/\.jsonl$/,"");return STAGES[name] || (name==="build_trace"?"문서 처리 과정":name==="stages"?"단계별 실행 기록":name.replace(/_/g," "));};
const pathOf = (id,path) => `/api/replays/${encodeURIComponent(id)}/files/${path}`;
export function Pager({offset=0,total=0,limit=PAGE,onChange}) {
 return total>limit && <div className="result-pagination"><span>{(offset+1).toLocaleString("ko")}–{Math.min(offset+limit,total).toLocaleString("ko")} / {total.toLocaleString("ko")}</span><div><Button className="btn btn-sm" disabled={!offset} onClick={()=>onChange(Math.max(0,offset-limit))}>이전</Button><Button className="btn btn-sm" disabled={offset+limit>=total} onClick={()=>onChange(offset+limit)}>다음</Button></div></div>;
}
function useContent(id,view,query={}) {
 const key=JSON.stringify(query);
 return useAsync(signal=>api(`/replays/${id}/content`,{signal,query:{view,...query}}),[id,view,key],{keep:false});
}
function SettingsBox({title,config}) {
 const parse=config?.parse;
 const chunking=config?.chunking;
 return <details className="settings-box" open={false}><summary><span>{title}</span><small>실험에 사용한 설정</small></summary>
  {parse ? <><div className="setting-highlights"><span>입력 <strong>{parse.op==='manual'?'교정된 파싱 원문':parse.op}</strong></span>{parse.params?.base_parser && <span>기본 파서 <strong>{parse.params.base_parser==='pymupdf'?'PyMuPDF':parse.params.base_parser}</strong></span>}</div>
   <StructuredData data={Object.fromEntries(Object.entries(parse.params || {}).filter(([k])=>!['content_ref','content','base_parser'].includes(k)))} /></>
   : chunking ? <><div className="setting-highlights">{chunking.stream?.op && <span>문서 구성 <strong>{chunking.stream.op}</strong></span>}<span>계층 <strong>{(chunking.levels||[]).map(l=>l.name).join(' · ')}</strong></span></div>
     {(chunking.levels||[]).map(level=><div className="chunk-level-setting" key={level.name}><strong>{level.name}{level.within?` · ${level.within} 안에서 분할`:''}</strong>{(level.steps||[]).map((s,i)=><div key={i}><span className="operator-label">{s.op}</span><StructuredData data={s.params || {}} /></div>)}</div>)}</>
   : <StructuredData data={config || {}} />}
 </details>;
}

export function Documents({id,info}) {
 const names=(info.documents||[]).map(d=>d.file||d.source_file).filter(Boolean);
 const [document,setDocument]=useState(names.find(n=>!/qsg/i.test(n))||names[0]||'');
 const [page,setPage]=useState(1);
 const data=useContent(id,'documents',{document,page});
 const result=data.data;
 useEffect(()=>{if(result?.pages && page>result.pages)setPage(result.pages);},[result,page]);
 return <div className="evidence-stack"><SettingsBox title="파싱 설정" config={{parse:info.config.parse}} />
  <section className="panel document-viewer"><div className="panel-heading"><div><h2>페이지별 파싱 본문</h2><p>실험에 저장된 문서를 페이지 단위로 읽습니다.</p></div>{result && <span className="subtle-badge">문서 {result.documents.length}개</span>}</div>
   <div className="document-toolbar"><Field label="문서"><Select value={result?.document || document} onChange={e=>{setDocument(e.target.value);setPage(1);}}>{(result?.documents||[]).map(d=><option key={d.source_file} value={d.source_file}>{d.source_file}{d.pages?` · ${d.pages}쪽`:''}</option>)}</Select></Field>
    <div className="document-page-control"><Button className="btn btn-sm" disabled={page<=1} onClick={()=>setPage(page-1)} aria-label="이전 PDF 페이지">이전</Button><label><span className="sr-only">PDF 페이지</span><input aria-label="PDF 페이지" type="number" min="1" max={result?.pages||1} value={page} onChange={e=>setPage(Math.max(1,Number(e.target.value)||1))}/><span>/ {result?.pages||'—'}쪽</span></label><Button className="btn btn-sm" disabled={!result || page>=result.pages} onClick={()=>setPage(page+1)} aria-label="다음 PDF 페이지">다음</Button></div>
   </div>
   <LoadState loading={data.loading} error={data.error} retry={data.reload}>페이지 본문을 불러오는 중입니다.</LoadState>
   {result && <><div className="reader-source-note"><span>커밋된 페이지 파싱 결과입니다. 본문과 구조를 아래에서 확인할 수 있습니다.</span>{info.original_documents?.includes(result.document)&&<a href={`/api/replays/${id}/original?document=${encodeURIComponent(result.document)}`} target="_blank" rel="noreferrer">원본 PDF 보기 ↗</a>}</div><article className="document-paper"><div className="document-page-heading"><span>{result.document}</span><strong>PDF {result.item.pdf_page||page}쪽{result.item.printed_page?` · 인쇄 ${result.item.printed_page}쪽`:''}</strong></div><DocumentText text={result.item.text || '이 페이지에는 추출된 본문이 없습니다.'}/>{result.item.blocks?.length>0&&<details className="technical-details"><summary>파싱된 블록 구조 {result.item.blocks.length}개</summary><StructuredData data={result.item.blocks}/></details>}</article></>}
  </section>
 </div>;
}

export function Chunks({id,info,initialQuery=''}) {
 const [query,setQuery]=useState(initialQuery),[offset,setOffset]=useState(0),[selected,setSelected]=useState(0);
 const [level,setLevel]=useState(info.config?.indexes?.[0]?.level || '');
 const data=useContent(id,'chunks',{q:query,offset,limit:PAGE,level});
 useEffect(()=>{setOffset(0);setSelected(0);},[query,level]);
 const rows=data.data?.items||[],chunk=rows[Math.min(selected,rows.length-1)];
 return <div className="evidence-stack"><SettingsBox title="청킹 설정" config={{chunking:info.config.chunking}} />
  <section className="panel"><div className="panel-heading"><div><h2>실제 생성된 청크</h2><p>청크의 본문과 출처, 계층 및 적용 모델을 확인합니다.</p></div><span className="subtle-badge">{(data.data?.total||0).toLocaleString('ko')}개</span></div>
   <div className="search-control"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><circle cx="10" cy="10" r="6.5"/><path d="m15 15 5 5"/></svg><TextInput type="search" aria-label="청크 검색" value={query} onChange={e=>setQuery(e.target.value)} placeholder="청크 본문, ID, 문서명 검색"/></div>
   <div className="chunk-level-filter"><Field label="청크 종류"><Select value={level} onChange={e=>setLevel(e.target.value)}><option value="">모든 계층</option>{(info.config?.chunking?.levels||[]).map(l=><option key={l.name} value={l.name}>{levelLabel(l.name)}</option>)}</Select></Field><p>검색 청크는 벡터 검색에 사용하는 단위입니다. 다른 계층에서는 앞뒤 맥락과 상위 묶음을 볼 수 있습니다.</p></div>
   <LoadState loading={data.loading} error={data.error} retry={data.reload}>청크를 불러오는 중입니다.</LoadState>
   {chunk ? <div className="content-split"><div className="item-list" aria-label="청크 목록">{rows.map((c,i)=><button key={c.chunk_id||i} type="button" className="item-option" aria-pressed={selected===i} onClick={()=>{setSelected(i);revealReader('.selected-content');}}><span className="item-eyebrow">{levelLabel(c.level||'chunk')} · PDF {(c.pdf_pages||[]).join(', ')}쪽</span><strong>{c.section_title || c.text?.slice(0,65) || c.chunk_id}</strong><span className="item-excerpt">{c.text?.slice(0,90)}</span><small>{c.token_count?.toLocaleString('ko')} 토큰 · {c.source_file}</small></button>)}</div>
    <article className="selected-content"><div className="selected-content-heading"><div><p className="eyebrow">{levelLabel(chunk.level || 'chunk')}</p><h3>{chunk.section_title || '청크 본문'}</h3></div><span className="subtle-badge">{chunk.token_count?.toLocaleString('ko')||'—'} 토큰</span></div>
     <p className="content-breadcrumb">{(chunk.section_path||[]).join(' / ')}</p><div className="source-tags"><span>{chunk.source_file}</span><span>PDF {(chunk.pdf_pages||[]).join(', ')}쪽</span>{chunk.parent_id && <span>상위 청크 있음</span>}</div>
     <DocumentText text={chunk.text}/>{chunk.applicable_models?.length>0 && <div className="model-scope"><strong>적용 모델</strong><div className="value-tags">{chunk.applicable_models.map(m=><span key={m}>{m}</span>)}</div></div>}
     <details className="technical-details"><summary>재현용 청크 식별 정보</summary><dl className="property-list"><div><dt>청크 ID</dt><dd>{chunk.chunk_id}</dd></div><div><dt>원문 위치</dt><dd>{chunk.char_start}–{chunk.char_end}</dd></div>{chunk.parent_id && <div><dt>상위 청크</dt><dd>{chunk.parent_id}</dd></div>}</dl></details>
    </article></div> : !data.loading && <Empty>검색 조건에 맞는 청크가 없습니다.</Empty>}
   <Pager offset={offset} total={data.data?.total} onChange={v=>{setOffset(v);setSelected(0);}}/>
  </section>
 </div>;
}

function QuestionSources({question,id}) {
 const [selected,setSelected]=useState(0);
 const sources=question.retrieved||[],source=sources[Math.min(selected,sources.length-1)];
 return source?<div className="question-source-reader"><div className="source-rank-picker" aria-label="검색된 근거 선택">{sources.map((r,i)=><button key={i} type="button" aria-pressed={selected===i} onClick={()=>setSelected(i)}><strong>{r.rank||i+1}위</strong><span>PDF {(r.pdf_pages||[r.pdf_page]).filter(Boolean).join(', ')}쪽</span></button>)}</div>
  <div className="source-detail"><div className="section-heading"><div><h4>{source.section_title||source.source_file}</h4><p className="evidence-source">{source.source_file} · PDF {(source.pdf_pages||[source.pdf_page]).filter(Boolean).join(', ')}쪽{source.score!=null?` · 점수 ${Number(source.score).toFixed(4)}`:''}</p></div><a className="text-action evidence-chunk-link" href={`/records?id=${id}&tab=chunks&q=${encodeURIComponent(source.chunk_id)}`}>청크와 출처 보기 →</a></div><div className="source-body reader-scroll" key={selected}><DocumentText text={source.text||'이 실행에는 근거 본문이 저장되지 않았습니다. 청크와 출처에서 확인하세요.'}/></div></div>
 </div>:<Empty>저장된 검색 근거가 없습니다.</Empty>;
}

export function Questions({id,generated,initialQuery=''}) {
 const [query,setQuery]=useState(initialQuery),[offset,setOffset]=useState(0),[selected,setSelected]=useState(0),[tab,setTab]=useState('sources');
 const data=useContent(id,'questions',{q:query,offset,limit:10});
 useEffect(()=>{setOffset(0);setSelected(0);},[query]);
 const rows=data.data?.items||[],question=rows[Math.min(selected,rows.length-1)];
 return <section className="panel"><div className="panel-heading"><div><h2>문항별 결과</h2><p>{generated?'질문을 고르면 검색 근거와 답변을 확인할 수 있습니다.':'답변 생성을 생략한 검색 평가입니다. 문항을 골라 검색 근거를 확인하세요.'}</p></div><span className="subtle-badge">{(data.data?.total||0).toLocaleString('ko')}문항</span></div>
  <div className="search-control"><TextInput type="search" aria-label="문항 검색" value={query} onChange={e=>setQuery(e.target.value)} placeholder="질문 또는 문항 ID 검색"/></div>
  <LoadState loading={data.loading} error={data.error} retry={data.reload}>문항 결과를 불러오는 중입니다.</LoadState>
  {question&&<div className="content-split question-split"><div className="item-list" aria-label="문항 목록">{rows.map((r,i)=><button type="button" key={r.run_id||r.question_id||i} className="item-option" aria-pressed={selected===i} onClick={()=>{setSelected(i);revealReader('.question-reader');}}><span className="item-eyebrow">{r.question_id||`문항 ${offset+i+1}`}</span><strong>{r.question}</strong><small>{r.error?'실행 오류':r.has_gold?(r.first_gold_rank?`첫 정답 근거 ${r.first_gold_rank}위`:'정답 근거를 찾지 못함'):'검색 결과 저장'}</small></button>)}</div>
   <article className="selected-content question-reader"><p className="eyebrow">{question.question_id||'질문'}</p><h3 className="question-title">{question.question}</h3>{question.error&&<p className="notice error">{question.error}</p>}
    <div className="reader-tabs" aria-label="문항 결과 종류">{[['sources',`검색 근거 ${question.retrieved.length}개`],...(question.answer?[['answer','생성 답변']]:[]),...(question.reference_answer?[['reference','참고 답변']]:[])].map(([key,label])=><button key={key} type="button" aria-pressed={tab===key} onClick={()=>setTab(key)}>{label}</button>)}</div>
    {tab==='answer'&&question.answer?<div className="reader-scroll"><DocumentText text={question.answer}/></div>:tab==='reference'&&question.reference_answer?<div className="reader-scroll"><DocumentText text={question.reference_answer}/></div>:<QuestionSources key={question.question_id+'-'+question.repeat} id={id} question={question}/>}
    <a className="text-action question-stage-link" href={`/records?id=${id}&tab=stages&q=${encodeURIComponent(question.question_id)}`}>이 문항의 단계별 입출력 보기 →</a>
   </article></div>}
  {!question&&!data.loading&&!data.error&&<Empty>검색 조건에 맞는 문항이 없습니다.</Empty>}
  <Pager offset={offset} total={data.data?.total} limit={10} onChange={v=>{setOffset(v);setSelected(0);}}/>
 </section>;
}

export function Stages({id,initialQuery=''}) {
 const [path,setPath]=useState(initialQuery?'stages/dense_retrieval.jsonl':''),[offset,setOffset]=useState(0),[query,setQuery]=useState(initialQuery),[selected,setSelected]=useState(0),[tab,setTab]=useState('input');
 const data=useContent(id,'stages',{path,offset,limit:10,q:query});
 const result=data.data,rows=result?.items||[],row=rows[Math.min(selected,rows.length-1)];
 const choosePath=value=>{setPath(value);setOffset(0);setSelected(0);};
 const name=row=>row.question||row.input?.question||stageLabel(row.stage||row.operator||path||result?.path||'');
 const stageName=(row?.stage||row?.operator||result?.path||'').toLowerCase();
 const fullTarget=/pars/.test(stageName)?['documents','전체 파싱 페이지 보기']:/embedd|vector_index/.test(stageName)?['vectors','저장된 전체 벡터 보기']:/chunk|index_text/.test(stageName)?['chunks','생성된 전체 청크 보기']:row?.question_id?['questions','이 문항의 검색 근거 보기']:null;
 return <section className="panel stage-reader-panel"><div className="panel-heading"><div><h2>단계별 입출력</h2><p>실행 단계와 항목을 선택하고, 입력·출력·설정을 나눠 확인합니다.</p></div></div>
  <div className="evidence-toolbar"><Field label="실행 단계"><Select value={result?.path||path} onChange={e=>choosePath(e.target.value)}>{(result?.choices||[]).map(c=><option key={c.path} value={c.path}>{stageLabel(c.path)} · {c.rows.toLocaleString('ko')}건</option>)}</Select></Field><Field label="문항 찾기"><TextInput type="search" value={query} onChange={e=>{setQuery(e.target.value);setOffset(0);setSelected(0);}} placeholder="문항 ID 또는 내용"/></Field></div>
  <LoadState loading={data.loading} error={data.error} retry={data.reload}>실행 과정을 불러오는 중입니다.</LoadState>
  {row?<div className="content-split stage-reader"><div className="item-list" aria-label="단계 실행 목록">{rows.map((r,i)=><button type="button" key={offset+i} className="item-option" aria-pressed={selected===i} onClick={()=>{setSelected(i);revealReader('.stage-reader .selected-content');}}><span className="item-eyebrow">{r.question_id||`실행 ${offset+i+1}`} · {r.status==='ok'?'완료':r.status}</span><strong>{name(r)}</strong><small>{r.duration_ms!=null?`${Number(r.duration_ms).toFixed(1)} ms`:stageLabel(r.operator||'')}</small></button>)}</div>
   <article className="selected-content"><div className="selected-content-heading"><h3>{name(row)}</h3><span className="subtle-badge">{row.duration_ms!=null?`${Number(row.duration_ms).toFixed(1)} ms`:row.status}</span></div>{row.error&&<p className="notice error">{row.error}</p>}
    <div className="reader-tabs" aria-label="단계 데이터 종류">{[['input','입력'],['output','출력'],['config','설정']].map(([key,label])=><button type="button" key={key} aria-pressed={tab===key} onClick={()=>setTab(key)}>{label}</button>)}</div>
    <section className="stage-data reader-scroll" aria-label={{input:'실제 입력',output:'실제 출력',config:'실행 설정'}[tab]} key={`${offset}-${selected}-${tab}`}><h4 className="sr-only">{{input:'입력',output:'출력',config:'설정'}[tab]}</h4><StructuredData data={row[tab]} primary/></section>{fullTarget&&<a className="text-action question-stage-link" href={`/records?id=${id}&tab=${fullTarget[0]}${row.question_id?`&q=${encodeURIComponent(row.question_id)}`:''}`}>{fullTarget[1]} →</a>}
   </article></div>:!data.loading&&!data.error&&<Empty>선택한 조건의 단계 실행이 없습니다.</Empty>}
  <Pager offset={offset} total={result?.total} limit={10} onChange={v=>{setOffset(v);setSelected(0);}}/>
 </section>;
}

export function Reports({id}) {
 const [path,setPath]=useState(''),[offset,setOffset]=useState(0);
 const data=useContent(id,'reports',{path,offset,limit:20});
 const result=data.data;
 return <section className="panel"><div className="panel-heading"><div><h2>실험 분석 자료</h2><p>실험에 첨부된 비교표와 분석 결과입니다.</p></div>{result?.path && <a className="text-action" href={pathOf(id,result.path)} download>파일 받기</a>}</div>
  <Field label="분석 자료"><Select value={result?.path||path} onChange={e=>{setPath(e.target.value);setOffset(0);}}>{(result?.choices||[]).map(c=><option value={c.path} key={c.path}>{c.path.replace(/^files\//,'').replace(/\.(jsonl?|csv|md)$/,'').replace(/_/g,' ')} · {sizeLabel(c.bytes)}</option>)}</Select></Field>
  <LoadState loading={data.loading} error={data.error} retry={data.reload}>분석 결과를 불러오는 중입니다.</LoadState>
  {result && <div className="report-content">{result.text?<DocumentText text={result.text}/>:<StructuredData data={result.data || result.items || []}/>}</div>}
  <Pager offset={offset} total={result?.total} onChange={setOffset}/>
 </section>;
}

export function Vectors({id,files}) {
 const paths=Object.keys(files).filter(p=>p.endsWith('.npy'));
 const [path,setPath]=useState(paths[0]),[offset,setOffset]=useState(0);
 const data=useAsync(signal=>api(`/replays/${id}/vectors`,{signal,query:{path,offset,limit:5}}),[id,path,offset],{keep:false});
 return <section className="panel"><div className="panel-heading"><div><h2>저장된 임베딩 벡터</h2><p>실험에서 사용한 벡터의 차원과 실제 값을 확인합니다.</p></div><a className="text-action" href={pathOf(id,path)} download>벡터 파일 받기</a></div>
  {paths.length>1 && <Field label="벡터"><Select value={path} onChange={e=>{setPath(e.target.value);setOffset(0);}}>{paths.map(p=><option key={p}>{p}</option>)}</Select></Field>}
  <LoadState loading={data.loading} error={data.error} retry={data.reload}>저장된 벡터를 읽는 중입니다.</LoadState>
  {data.data && <><div className="metric-grid compact"><div><span>벡터 수</span><strong>{data.data.shape[0].toLocaleString('ko')}</strong></div><div><span>차원</span><strong>{data.data.shape[1].toLocaleString('ko')}</strong></div><div><span>자료형</span><strong>{data.data.dtype}</strong></div></div>
   <div className="vector-list">{data.data.items.map((vector,i)=>{const min=Math.min(...vector),max=Math.max(...vector),norm=Math.sqrt(vector.reduce((a,v)=>a+v*v,0));const step=Math.ceil(vector.length/128);return <article key={i}><div className="section-heading"><h3>벡터 #{offset+i}</h3><span>L2 norm {norm.toFixed(4)} · 최솟값 {min.toFixed(4)} · 최댓값 {max.toFixed(4)}</span></div><div className="vector-heatmap" aria-label={`벡터 ${offset+i}의 차원별 분포`}>{Array.from({length:Math.ceil(vector.length/step)},(_,j)=>{const v=vector.slice(j*step,(j+1)*step).reduce((a,b)=>a+b,0)/step;return <i key={j} title={`차원 ${j*step}–${Math.min((j+1)*step,vector.length)-1}: 평균 ${v.toFixed(6)}`} style={{background:`rgba(${v<0?'112,78,184':'39,100,231'},${0.15+Math.min(1,Math.abs(v)/Math.max(Math.abs(min),max))*0.85})`}}/>;})}</div><details className="technical-details"><summary>차원별 실제 값 {vector.length.toLocaleString('ko')}개</summary><div className="vector-values">{vector.map((v,j)=><span key={j}><small>{j}</small>{v.toPrecision(5)}</span>)}</div></details></article>;})}</div>
   <Pager offset={offset} total={data.data.rows} limit={5} onChange={setOffset}/>
  </>}
 </section>;
}

export function WorkResults({id}) {
 const data=useContent(id,'work');
 return <section className="panel"><div className="panel-heading"><h2>저장된 단계별 결과</h2></div><LoadState loading={data.loading} error={data.error} retry={data.reload}>작업 결과를 불러오는 중입니다.</LoadState>{(data.data?.items||[]).map((row,i)=><details key={i} className="data-group"><summary>{stageLabel(row.stage)}<span className="subtle-badge">완료</span></summary><StructuredData data={row.summary}/><StructuredData data={row.payload}/></details>)}</section>;
}
