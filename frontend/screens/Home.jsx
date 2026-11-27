import { ExperimentTitle } from "../components/ExperimentTitle.jsx";
import { Empty, LoadState, ScreenTitle } from "../components/ui.jsx";
import { api } from "../lib/api.js";
import { creatorLabel, pusherLabel, fmtTime } from "../lib/format.js";
import { useAsync } from "../lib/hooks.js";
import { useJobs } from "../lib/jobs.js";
import { recordHref } from "../lib/records.js";
import { href } from "../lib/router.js";
import { isEvaluation, RecordResult, ReproductionTag, resultType, SyncStatus } from "./Records.jsx";

export function Home({active}) {
 const {finished}=useJobs();
 const summary=useAsync(signal=>api('/replays/summary',{signal}),[finished],{enabled:active});
 const recent=useAsync(signal=>api('/replays',{signal,query:{scope:'experiments',limit:6,compact:true}}),[finished],{enabled:active});
 const pinned=useAsync(signal=>api('/replays',{signal,query:{pinned:true,scope:'experiments',limit:3,compact:true}}),[finished],{enabled:active});
 const data=summary.data;
 return <section id="view-home" className="view-section lab-page home-page"><header className="page-head"><div><p className="eyebrow">RESEARCH WORKSPACE</p><ScreenTitle>실험실 개요</ScreenTitle><p>실제 처리 결과를 읽고, 실험을 비교하고, 같은 조건으로 재현합니다.</p></div><SyncStatus last={data?.last_sync} onSync={()=>{summary.reload();recent.reload();}}/></header>
  <LoadState loading={summary.loading} error={summary.error} retry={summary.reload}>실험실 현황을 불러오는 중입니다.</LoadState>
  <div className="dashboard-stats"><a href={href('records')}><span>전체 실험</span><strong>{data?.experiments??'—'}<small>개</small></strong><p>평가 {(data?.categories?.web_experiment||0)+(data?.categories?.server_experiment||0)} · 분석 {data?.categories?.web_experiment_published||0}</p></a><a href={href('records')}><span>재현 확인</span><strong>{data?.states?.reproduced??0}<small>개</small></strong><p>동일한 조건으로 실행해 결과 확인</p></a><a href={href('submission')}><span>제출 후보</span><strong>{data?.pinned??0}<small>개</small></strong><p>고정된 결과로 제출 설정</p></a></div>
  <div className="dashboard-layout"><section className="panel"><div className="panel-heading"><div><p className="eyebrow">RECENT EXPERIMENTS</p><h2>최근 실험 결과</h2></div><a className="text-action" href={href('records')}>전체 보기</a></div>
   <LoadState loading={recent.loading} error={recent.error} retry={recent.reload}>최근 실험을 불러오는 중입니다.</LoadState>
   <div className="recent-experiments">{(recent.data?.records||[]).map(r=><article key={r.record_id}><div><div className="record-type-line"><span className={`type-label ${isEvaluation(r)?'evaluation':'analysis'}`}>{resultType(r)}</span>{isEvaluation(r)&&<ReproductionTag state={r.reproduction}/>}</div><h3><a aria-label={r.title} href={recordHref(r.record_id)}><ExperimentTitle title={r.title}/></a></h3><p>{pusherLabel(r)}<span>·</span>{fmtTime(r.created_at)}</p></div><RecordResult record={r}/></article>)}</div>
  </section><aside className="dashboard-side"><section className="panel"><div className="panel-heading"><h2>실험 결과 읽기</h2></div><p>실험 하나에서 설정과 실제 데이터를 함께 확인할 수 있습니다.</p><ul className="reading-guide"><li><span>파싱</span><p>사용한 파서와 페이지별 실제 본문</p></li><li><span>청킹</span><p>분할 조건과 생성된 청크·출처</p></li><li><span>검색·리랭킹</span><p>문항별 후보 순위와 선택된 근거</p></li><li><span>재현</span><p>단계별 입출력과 검증 이력</p></li></ul></section>
   <section className="panel"><div className="panel-heading"><h2>제출 준비</h2></div>{pinned.data?.records?.length?<ul className="plain-list">{pinned.data.records.map(r=><li key={r.record_id}><a aria-label={r.title} href={recordHref(r.record_id)}><ExperimentTitle title={r.title}/></a></li>)}</ul>:<div className="small-empty"><strong>고정된 실험이 없습니다.</strong><p>실험의 재현·제출 탭에서 제출 후보를 고정할 수 있습니다.</p></div>}<a className="btn" href={href('submission')}>제출 설정 열기</a></section>
  </aside></div>
 </section>;
}
