import {ParsedBlocks,SourceComparison} from './ParsedPage.jsx';
import {AnalysisReport} from './AnalysisReports.jsx';
import {StageEvidence} from './StageEvidence.jsx';
import {VectorHeatmap,ProcessingFlow} from './EvidenceCharts.jsx';
import {SettingsInspector} from './SettingsInspector.jsx';
import {Modal} from './Modal.jsx';
import { useEffect, useState } from "react";
import { api } from "../lib/api.js";
import { useAsync } from "../lib/hooks.js";
import { setRouteParams } from "../lib/router.js";
import { sizeLabel } from "../lib/format.js";
import { Button, Empty, LoadState, Tag } from "./ui.jsx";
import { Field, Select, TextInput } from "./form.jsx";
import { DocumentText, ExpandableText, PipelineView, StructuredData } from "./ResultData.jsx";

const durationLabel = ms=>ms>=1000?`${(ms/1000).toFixed(1)}초`:`${Number(ms).toFixed(1)} ms`;
const PAGE = 20;
const revealReader = selector => {if(matchMedia('(max-width:760px)').matches)requestAnimationFrame(()=>document.querySelector(selector)?.scrollIntoView({block:'start',behavior:'smooth'}));};
const levelLabel = value => ({group:'근거 묶음',window:'겹침을 포함한 구간',chunk:'검색 청크'}[value] || value);
const STAGES = {"context.budget":"최종 문맥 구성","post.expand_evidence_groups":"근거 묶음 확장","query.raw":"질문 전처리","fuse.rrf":"검색 결과 결합",expand_evidence_groups:"근거 묶음 확장",build_index:"문서 처리 전체",index_text:"검색용 본문 구성",vector_indexing:"벡터 DB 등록","retrieve.dense":"벡터 검색","retrieve.bm25":"키워드 검색",document_processing:"문서 전처리",query_processing:"질문 전처리",query_embedding:"질문 임베딩",dense_retrieval:"벡터 검색",bm25_retrieval:"키워드 검색",rrf_fusion:"검색 결과 결합",reranking:"리랭킹",context_assembly:"답변 근거 선택",prompt_construction:"프롬프트 구성",llm_generation:"답변 생성",citation_validation:"출처 검증",rag_pipeline:"전체 파이프라인",parse:"문서 파싱",chunking:"청킹",embedding:"임베딩",pdf_parsing:"문서 파싱"};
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
 const names=(info.documents||[]).map(d=>d.file||d.source_file).filter(Boolean),params=new URLSearchParams(location.search);
 const [document,setDocument]=useState(params.get('document')||names.find(n=>!/qsg/i.test(n))||names[0]||''),[page,setPage]=useState(Number(params.get('page'))||1),[mode,setMode]=useState('parsed'),[settings,setSettings]=useState(false),[find,setFind]=useState('');
 const data=useContent(id,'documents',{document,page}),result=data.data;
 const choosePage=n=>{setPage(n);setRouteParams({page:n,document});};
 const changeDocument=value=>{setDocument(value);setPage(1);setRouteParams({document:value,page:1});};
 const roleLabel=role=>({cover:'표지',toc:'목차',navigation:'탐색',body:'본문'}[role]||'본문');
 useEffect(()=>{if(result?.pages&&page>result.pages)setPage(result.pages);},[result,page]);
 return <div className="evidence-v3 parsed-document-view"><section className="panel"><div className="panel-heading"><div><h2>파싱된 문서</h2><p>문서와 페이지를 골라 제목·본문·절차·표가 어떻게 파싱되었는지 확인합니다.</p></div><Button onClick={()=>setSettings(true)}>파싱 설정</Button></div>
 <div className="document-toolbar"><Field label="문서"><Select value={result?.document||document} onChange={e=>changeDocument(e.target.value)}>{(result?.documents||[]).map(d=><option key={d.source_file} value={d.source_file}>{d.source_file} · {d.pages}쪽</option>)}</Select></Field><div className="document-page-control"><Button disabled={page<=1} onClick={()=>choosePage(page-1)} aria-label="이전 PDF 페이지">이전</Button><label><input aria-label="PDF 페이지" type="number" min="1" max={result?.pages||1} value={page} onChange={e=>choosePage(Math.max(1,Number(e.target.value)||1))}/><span>/ {result?.pages||'—'}쪽</span></label><Button disabled={!result||page>=result.pages} onClick={()=>choosePage(page+1)} aria-label="다음 PDF 페이지">다음</Button></div></div>
 <LoadState loading={data.loading} error={data.error} retry={data.reload}>파싱된 페이지를 읽는 중입니다.</LoadState>
 {result&&<div className="page-browser"><aside className="page-outline"><TextInput type="search" aria-label="파싱 페이지 찾기" value={find} onChange={e=>setFind(e.target.value)} placeholder="제목 또는 쪽 번호 찾기"/><div className="page-outline-list">{(result.navigation||[]).filter(n=>!find||`${n.pdf_page} ${n.title}`.includes(find)).map(n=><button type="button" key={n.page} aria-current={page===n.page?'page':undefined} onClick={()=>choosePage(n.page)}><span>{n.pdf_page}</span><div><small>{roleLabel(n.role)}</small><strong>{n.title||`PDF ${n.pdf_page}쪽`}</strong></div></button>)}</div></aside><article className="parsed-page-detail"><header className="document-page-heading"><strong>PDF {result.item.pdf_page||page}쪽 <span className="subtle-badge">{roleLabel(result.item.page_role)}</span></strong><span>{result.item.blocks?.length||0}개 의미 블록</span></header><div className="reader-tabs">{[['parsed','파싱 결과'],['structure','블록 구조'],['pdf','원본 PDF']].map(([key,label])=><button key={key} type="button" aria-pressed={mode===key} onClick={()=>setMode(key)}>{label}</button>)}</div>
 {mode==='pdf'?<div className="page-original-image reader-scroll"><img alt={`${result.document} 원본 PDF ${page}쪽`} src={`/api/replays/${id}/page-image?document=${encodeURIComponent(result.document)}&page=${page}`}/></div>:mode==='structure'?<div className="block-structure-list reader-scroll">{(result.item.blocks||[]).map((b,i)=><article key={i}><span className="block-index">{i+1}</span><div><span className="subtle-badge">{{heading:'제목',paragraph:'본문',procedure:'절차',table_row:'표 행',warning:'주의',figure:'그림 설명'}[b.kind]||b.kind}</span><DocumentText text={b.text}/>{b.applicable_models?.length>0&&<p className="block-condition">적용 모델: {b.applicable_models.join(', ')}</p>}</div></article>)}</div>:<div className="parsed-page-body reader-scroll"><ParsedBlocks item={result.item}/></div>}
 <footer className="parsed-page-footer"><span>{result.document}</span><a href={`/api/replays/${id}/original?document=${encodeURIComponent(result.document)}#page=${page}`} target="_blank" rel="noreferrer">이 페이지의 원본 열기 ↗</a></footer></article></div>}
 </section><Modal id="parsing-settings" open={settings} title="실행에 사용한 파싱 설정" onClose={()=>setSettings(false)}><SettingsInspector config={info.config} initial="parse"/></Modal></div>;
}

export function Chunks({id,info,initialQuery=''}) {
 const [query,setQuery]=useState(initialQuery),[offset,setOffset]=useState(0),[selected,setSelected]=useState(0),[settings,setSettings]=useState(false);
 const [level,setLevel]=useState(initialQuery?'':info.config?.indexes?.[0]?.level||'');
 const data=useContent(id,'chunks',{q:query,offset,limit:PAGE,level});
 useEffect(()=>{setOffset(0);setSelected(0);},[query,level]);
 const rows=data.data?.items||[],chunk=rows[Math.min(selected,rows.length-1)];
 const highlight=(chunk?.text||'').split('\n').find(t=>t.length>35&&!/^[#|>]/.test(t))?.slice(0,35)||'';
 return <section className="panel evidence-v3 chunk-comparison"><div className="panel-heading"><div><h2>청크와 실제 문서 비교</h2><p>청크를 고르면 같은 페이지의 파싱 원문 또는 PDF와 나란히 볼 수 있습니다.</p></div><Button onClick={()=>setSettings(true)}>청킹 설정</Button></div><div className="evidence-toolbar"><Field label="청크 검색"><TextInput type="search" aria-label="청크 검색" value={query} onChange={e=>setQuery(e.target.value)} placeholder="청크 본문, ID, 문서명"/></Field><Field label="청크 종류"><Select value={level} onChange={e=>setLevel(e.target.value)}><option value="">모든 계층</option>{(info.config?.chunking?.levels||[]).map(l=><option value={l.name} key={l.name}>{levelLabel(l.name)}</option>)}</Select></Field><span className="subtle-badge">{(data.data?.total||0).toLocaleString('ko')}개</span></div>
 <LoadState loading={data.loading} error={data.error} retry={data.reload}>청크와 출처를 읽는 중입니다.</LoadState>
 {chunk?<div className="content-split"><div className="item-list" aria-label="청크 목록">{rows.map((r,i)=><button type="button" key={r.chunk_id||i} className="item-option" aria-pressed={selected===i} onClick={()=>{setSelected(i);revealReader('.comparison-result');}}><span className="item-eyebrow">{levelLabel(r.level)} · PDF {(r.pdf_pages||[]).join(', ')}쪽</span><strong>{r.section_title||r.text?.replace(/^#+\s*/,'').slice(0,75)}</strong><small>{r.source_file}</small></button>)}</div><div className="selected-content"><SourceComparison key={chunk.chunk_id} id={id} sourceFile={chunk.source_file} pages={chunk.pdf_pages} highlight={highlight} label="청크"><section><div className="selected-content-heading"><div><span className="eyebrow">생성된 청크</span><h3>{chunk.section_title||levelLabel(chunk.level)}</h3></div><span className="subtle-badge">{chunk.token_count?.toLocaleString('ko')||'—'}토큰</span></div><p className="evidence-source">{chunk.source_file} · PDF {(chunk.pdf_pages||[]).join(', ')}쪽</p><div className="chunk-body reader-scroll"><DocumentText text={chunk.text}/></div><footer className="reader-provenance"><span>{levelLabel(chunk.level)}</span><span>원문 범위 {chunk.char_start}–{chunk.char_end}</span></footer></section></SourceComparison></div></div>:!data.loading&&<Empty>조건에 맞는 청크가 없습니다.</Empty>}
 <Pager offset={offset} total={data.data?.total} onChange={v=>{setOffset(v);setSelected(0);}}/><Modal id="chunk-settings" open={settings} title="실행에 사용한 청킹 설정" onClose={()=>setSettings(false)}><SettingsInspector config={info.config} initial="chunking"/></Modal></section>;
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

export function Stages({id,info={},initialQuery=''}) {
 const [path,setPath]=useState(initialQuery?'stages/dense_retrieval.jsonl':''),[offset,setOffset]=useState(0),[query,setQuery]=useState(initialQuery),[selected,setSelected]=useState(0),[tab,setTab]=useState('input');
 const data=useContent(id,'stages',{path,offset,limit:10,q:query});
 const result=data.data,rows=result?.items||[],summaryRow=rows[Math.min(selected,rows.length-1)];
 const full=useContent(id,'stages',{path:result?.path||path,offset:offset+selected,limit:1,q:query,complete:true});
 const row=full.data?.items?.[0]||summaryRow;
 const choosePath=value=>{setPath(value);setOffset(0);setSelected(0);};
 const name=row=>row.question||row.input?.question||stageLabel(row.stage||row.operator||path||result?.path||'');
 const stageName=(row?.stage||row?.operator||result?.path||'').toLowerCase();
 const fullTarget=/pars/.test(stageName)?['documents','전체 파싱 페이지 보기']:/embedd|vector_index/.test(stageName)?['vectors','저장된 전체 벡터 보기']:/chunk|index_text/.test(stageName)?['chunks','생성된 전체 청크 보기']:row?.question_id?['questions','이 문항의 검색 근거 보기']:null;
 return <section className="panel stage-reader-panel"><div className="panel-heading"><div><h2>단계별 입출력</h2><p>실행 단계와 항목을 선택하고, 입력·출력·설정을 나눠 확인합니다.</p></div></div>
  <div className="evidence-toolbar"><Field label="실행 단계"><Select value={result?.path||path} onChange={e=>choosePath(e.target.value)}>{(result?.choices||[]).map(c=><option key={c.path} value={c.path}>{stageLabel(c.path)} · {c.rows.toLocaleString('ko')}건</option>)}</Select></Field><Field label="문항 찾기"><TextInput type="search" value={query} onChange={e=>{setQuery(e.target.value);setOffset(0);setSelected(0);}} placeholder="문항 ID 또는 내용"/></Field></div>
  <LoadState loading={data.loading} error={data.error} retry={data.reload}>실행 과정을 불러오는 중입니다.</LoadState>
  {row?<div className="content-split stage-reader"><div className="item-list" aria-label="단계 실행 목록">{rows.map((r,i)=><button type="button" key={offset+i} className="item-option" aria-pressed={selected===i} onClick={()=>{setSelected(i);revealReader('.stage-reader .selected-content');}}><span className="item-eyebrow">{r.question_id||`실행 ${offset+i+1}`} · {r.status==='ok'?'완료':r.status}</span><strong>{name(r)}</strong><small>{r.duration_ms!=null?durationLabel(r.duration_ms):stageLabel(r.operator||'')}</small></button>)}</div>
   <article className="selected-content"><div className="selected-content-heading"><h3>{name(row)}</h3><span className="subtle-badge">{row.duration_ms!=null?durationLabel(row.duration_ms):row.status}</span></div>{row.error&&<p className="notice error">{row.error}</p>}
    <div className="reader-tabs" aria-label="단계 데이터 종류">{[['input','입력'],['output','출력'],['config','설정']].map(([key,label])=><button type="button" key={key} aria-pressed={tab===key} onClick={()=>setTab(key)}>{label}</button>)}</div>
    <section className="stage-data reader-scroll" aria-busy={full.loading} aria-label={{input:'실제 입력',output:'실제 출력',config:'실행 설정'}[tab]} key={`${offset}-${selected}-${tab}`}><h4 className="sr-only">{{input:'입력',output:'출력',config:'설정'}[tab]}</h4><StageEvidence row={row} tab={tab} id={id} info={info}/></section>{fullTarget&&<a className="text-action question-stage-link" href={`/records?id=${id}&tab=${fullTarget[0]}${row.question_id?`&q=${encodeURIComponent(row.question_id)}`:''}`}>{fullTarget[1]} →</a>}
   </article></div>:!data.loading&&!data.error&&<Empty>선택한 조건의 단계 실행이 없습니다.</Empty>}
  <Pager offset={offset} total={result?.total} limit={10} onChange={v=>{setOffset(v);setSelected(0);}}/>
 </section>;
}

export function Reports({id,info={}}) {
 const [path,setPath]=useState(''),[offset,setOffset]=useState(0);
 const data=useContent(id,'reports',{path,offset,limit:20}),result=data.data;
 return <section className="panel evidence-v3 analysis-report-view"><div className="panel-heading"><div><h2>분석 자료</h2><p>비교 결과와 재현 대조 자료를 항목별로 확인합니다.</p></div>{result?.path&&<a className="btn" href={pathOf(id,result.path)} download>원본 파일 받기</a>}</div><div className="report-file-tabs" aria-label="분석 자료 선택">{(result?.choices||[]).map(c=><button type="button" key={c.path} aria-pressed={result.path===c.path} onClick={()=>{setPath(c.path);setOffset(0);}}>{c.label||c.path.replace(/^files\//,'').replace(/\.(jsonl?|csv|md)$/,'').replace(/_/g,' ')}</button>)}</div><LoadState loading={data.loading} error={data.error} retry={data.reload}>분석 결과를 읽는 중입니다.</LoadState>{result&&<div className="report-view-content" key={result.path}><AnalysisReport result={result} id={id} info={info}/></div>}<Pager offset={offset} total={result?.total} onChange={setOffset}/></section>;
}

export function Vectors({id,files,info={}}) {
 const paths=Object.keys(files).filter(p=>p.endsWith('.npy'));
 const [path,setPath]=useState(paths[0]),[offset,setOffset]=useState(0),[selected,setSelected]=useState(0),[view,setView]=useState('input');
 const data=useAsync(signal=>api(`/replays/${id}/vectors`,{signal,query:{path,offset,limit:5}}),[id,path,offset],{keep:false});
 const result=data.data,vector=result?.items?.[selected],meta=result?.metadata?.[selected],spec=info.config?.indexes?.find(i=>i.name===meta?.index);
 const norm=vector?Math.sqrt(vector.reduce((a,n)=>a+n*n,0)):null;
 const highlight=(meta?.embedding_text||'').split('\n').find(t=>t.length>35&&!/^[#|>]/.test(t))?.slice(0,35)||'';
 return <section className="panel evidence-v3 vector-comparison"><div className="panel-heading"><div><h2>임베딩 입력과 실제 문서 비교</h2><p>벡터를 고르면 임베딩에 넣은 정확한 본문과 원문 페이지를 함께 볼 수 있습니다.</p></div><a className="btn" href={pathOf(id,path)} download>벡터 파일 받기</a></div><LoadState loading={data.loading} error={data.error} retry={data.reload}>벡터와 원문 연결을 읽는 중입니다.</LoadState>
 {result&&<><div className="vector-summary-strip"><span>벡터 <strong>{result.shape[0].toLocaleString('ko')}개</strong></span><span><strong>{result.shape[1].toLocaleString('ko')}차원</strong></span><span>{spec?.embedder?.params?.model||result.dtype}</span></div><div className="content-split"><div className="item-list">{result.items.map((v,i)=><button type="button" className="item-option" key={i} aria-pressed={selected===i} onClick={()=>setSelected(i)}><span className="item-eyebrow">벡터 #{offset+i+1}</span><strong>{result.metadata?.[i]?.section_title||result.metadata?.[i]?.source_file||'저장된 벡터'}</strong><small>{result.metadata?.[i]?.pdf_pages?.length?`PDF ${result.metadata[i].pdf_pages.join(', ')}쪽`:result.dtype}</small><VectorHeatmap vector={v} row={offset+i}/></button>)}</div><div className="selected-content">{vector&&<SourceComparison key={meta?.chunk_id||offset+selected} id={id} sourceFile={meta?.source_file} pages={meta?.pdf_pages} highlight={highlight} label="임베딩 입력"><section><div className="selected-content-heading"><h3>벡터 #{offset+selected+1}</h3><span className="subtle-badge">{result.shape[1]}차원</span></div><div className="reader-tabs">{[['input','임베딩 입력'],['distribution','벡터 분포'],['values','실제 수치']].map(([k,l])=><button key={k} type="button" aria-pressed={view===k} onClick={()=>setView(k)}>{l}</button>)}</div>{view==='input'?<div className="reader-scroll embedding-input">{meta?.embedding_text===''?<p className="proof-caption">저장된 임베딩 입력은 빈 문자열입니다.</p>:<DocumentText text={meta?.embedding_text??'이 파일에는 임베딩 입력 본문 연결 정보가 없습니다.'}/>}</div>:view==='distribution'?<div className="vector-distribution-view"><VectorHeatmap vector={vector} row={offset+selected}/><p>색은 차원별 값의 부호와 크기입니다. 각 칸에 마우스를 올리면 해당 차원 구간의 값을 볼 수 있습니다.</p><dl className="stage-facts"><div><dt>L2 norm</dt><dd>{norm.toFixed(5)}</dd></div><div><dt>최솟값</dt><dd>{Math.min(...vector).toFixed(5)}</dd></div><div><dt>최댓값</dt><dd>{Math.max(...vector).toFixed(5)}</dd></div></dl></div>:<div className="vector-values reader-scroll">{vector.map((n,i)=><span key={i}><small>{i}</small>{n.toPrecision(5)}</span>)}</div>}<footer className="reader-provenance">검색 인덱스 {meta?.index||'—'} · 저장 행 {offset+selected}</footer></section></SourceComparison>}</div></div><Pager offset={offset} total={result.rows} limit={5} onChange={n=>{setOffset(n);setSelected(0);}}/></>}
 </section>;
}

export function WorkResults({id}) {
 const data=useContent(id,'work');
 return <section className="panel"><div className="panel-heading"><h2>저장된 단계별 결과</h2></div><LoadState loading={data.loading} error={data.error} retry={data.reload}>작업 결과를 불러오는 중입니다.</LoadState>{(data.data?.items||[]).map((row,i)=><details key={i} className="data-group"><summary>{stageLabel(row.stage)}<span className="subtle-badge">완료</span></summary><StructuredData data={row.summary}/><StructuredData data={row.payload}/></details>)}</section>;
}
