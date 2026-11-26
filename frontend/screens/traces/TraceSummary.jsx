import { experiments } from '../../lib/resources.js';
import { RemoteResultTools } from '../../components/remote-sync/RemoteSync.jsx';
import { useState } from 'react';
import { Field, Checkbox } from '../../components/form.jsx';
import { Button, Status, Track } from '../../components/ui.jsx';
import { FriendlyError } from '../../components/FriendlyError.jsx';
import { PdfSourceLinks } from '../../components/previews.jsx';
import { Term } from '../../components/Glossary.jsx';
import { api } from '../../lib/api.js';
import { useAction } from '../../lib/hooks.js';
import { href, navigate } from '../../lib/router.js';
import { plain } from '../../lib/glossary.js';
import { stageLabel } from '../../lib/labels.js';

export function Highlight({ text='', question='' }) {
  const words=[...new Set(question.match(/[가-힣A-Za-z0-9-]{2,}/g) || [])];
  if (!words.length) return text;
  const escaped=words.map(word=>word.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'));
  const pattern=new RegExp(`(${escaped.join('|')})`,'gi');
  return text.split(pattern).map((part,i)=>words.some(word=>word.toLowerCase()===part.toLowerCase()) ? <mark key={i}>{part}</mark> : part);
}
export function TraceSummary({ data, traceId, runId }) {
  const [repeat,repeating]=useAction(async()=>{const result=await api(`/learning/traces/${traceId}/experiment`,{method:'POST'});experiments.reload();navigate(`/experiments?new=repeat&base=${result.experiment.experiment_id}`);});
  const [copied,setCopied]=useState('');
  const [open,opening]=useAction(async rerun=>{
    if (rerun) {
      const result=await api(`/learning/traces/${encodeURIComponent(traceId)}/rerun`,{method:'POST',sendKey:true});
      navigate(href('traces',{trace:result.trace_id}));return;
    }
    const created=await api(`/learning/traces/${encodeURIComponent(traceId)}/work`,{method:'POST'});
    navigate(href('rag-work',{work:created.work_id,stage:created.stage || 'parse',example:'1',from_trace:traceId}));
  });
  const configInfo={trace_id:traceId,config_hash:data.config_hash,index_version:data.index_version,config:data.config};
  const verdictClass=data.gold.length ? (data.gold_used===true?'verdict-good':'verdict-miss') : 'verdict-none';
  const verdictText=data.gold.length ? (data.gold_used===true ? '정답 쪽을 찾았어요' : '정답 쪽을 놓쳤어요') : '정답 판정 없음';
  return <section className="trace-answer-card" aria-label="질문 답 근거 판정">
    <div className="trace-qa">
      <div className="qa-line"><span className="route-badge" aria-hidden="true">Q</span><p className="trace-question"><span className="sr-only">질문 </span>{data.question || '문서를 준비한 실행이에요.'}</p></div>
      <div className="qa-line"><span className="route-badge answer" aria-hidden="true">A</span><div className="trace-answer" aria-label="모델 답"><span className="sr-only">모델 답</span><p>{data.answer}</p></div></div>
    </div>
    <div className="trace-facts">
      <span className={`trace-verdict fact-chip ${verdictClass}`} >{verdictText}</span>
      {data.validation_text && <span className="fact-chip">{data.validation_text}</span>}
      <span className="fact-chip">전체 {data.seconds.toFixed(2)}초</span>
      <span className="trace-citation-chips" aria-label="답의 근거 쪽수">{data.citations.map((row,i)=><PdfSourceLinks key={i} source={row} citation/>)}</span>
    </div>
    {data.gold.length > 0 ? <p className="small faint trace-gold">정답 쪽 · {data.gold.map(row=>`${row.source_file} p.${row.pdf_page}`).join(', ')} · {data.verdict}</p>
      : data.question && <p className="small faint trace-gold">이 질문은 정답 데이터에 없어 맞았는지 판정하지 않아요.</p>}
    {data.gold_used===false && <section className="trace-diagnosis" aria-label="어디서 놓쳤나"><h4>어디서 놓쳤나</h4><p>{data.diagnosis.message}</p>
      <ol className="diagnosis-route">{data.diagnosis.stations.map((station,i)=><li key={i} data-survived={station.survived?'':undefined}>{plain(station.kind)} · {station.rank ? `${station.rank}위` : station.recorded ? '정답 쪽 없음' : '기록 없음'}</li>)}</ol>
      {data.diagnosis.option && <Button onClick={()=>open(false)} busy={opening.busy}>놓친 역의 설정 바꿔 보기</Button>}
    </section>}
    {data.error && <FriendlyError error={data.error}/>}
    <div className="trace-made-with" aria-label="이 답을 만든 설정">
      <span className="trace-made-label">설정</span>
      <ul className="trace-setting-chips">{data.settings.map((item,i)=><li key={i}>{item}</li>)}</ul>
      <button type="button" className="link-btn trace-copy-config" title={`설정 해시 ${data.config_hash || '기록 없음'} · 색인 ${data.index_version || '기록 없음'}`} onClick={async()=>{await navigator.clipboard.writeText(JSON.stringify(configInfo,null,2));setCopied('복사했어요.');}}>설정 정보 복사</button><span role="status" className="small faint">{copied}</span>
    </div>
    <div className="actions trace-summary-actions"><Button className="btn btn-primary" busy={repeating.busy} onClick={repeat}>하나만 바꿔 다시 실험</Button><Button busy={opening.busy} onClick={()=>open(false)}>이 설정으로 단계별 작업 열기</Button><Button busy={opening.busy} disabled={!data.question || !data.config?.parse} onClick={()=>open(true)}>이 질문 다시 실행</Button>{runId && <RemoteResultTools kind="run" recordId={runId} showBadge={false}/>}</div>
    <Status error={opening.error || repeating.error}/>
  </section>;
}

export function TraceChunkCards({ station, question }) {
  if (['rag_pipeline','workbench_step','build_index'].includes(station.kind)) return null;
  return <section className="trace-readable-output" aria-label="역의 조각 카드"><h3>{stageLabel(station.stage_name || station.kind)} · 입력 → 출력</h3><p className="note">입력: {station.input?.question || station.input?.normalized || "앞 역에서 준비한 결과를 받아요."}</p>
    {station.rows?.length ? <ol className="rows">{station.rows.map((row,i)=><li key={i}><strong>{row.rank || i+1}위 · 문서 조각</strong><PdfSourceLinks source={row.chunk || row}/>
      {row.score != null && <><Track pct={Math.max(0,Math.min(1,Number(row.score)))*100}/><small>점수 {Number(row.score).toFixed(4)}</small></>}
      <p><Highlight text={row.text || row.chunk?.text || ''} question={question}/></p></li>)}</ol>
      : <p>{station.output?.answer || station.output?.normalized || station.summary_text}</p>}
  </section>;
}
