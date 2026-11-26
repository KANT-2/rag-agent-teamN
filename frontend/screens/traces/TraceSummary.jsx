import { experiments } from '../../lib/resources.js';
import { RemoteResultTools } from '../../components/remote-sync/RemoteSync.jsx';
import { FlowStrip } from '../../components/FlowStrip.jsx';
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
  return <section className="trace-answer-card" aria-label="질문 답 근거 판정"><FlowStrip stage="retrieval" traceId={traceId}/>
    <h3>질문에 도착한 답</h3>
    <p className="trace-question"><strong>질문</strong> {data.question || '문서를 준비한 실행이에요.'}</p>
    <div className="trace-answer" aria-label="모델 답"><strong>모델 답</strong><p>{data.answer}</p></div>
    <div className="trace-citation-chips" aria-label="답의 근거 쪽수">{data.citations.map((row,i)=><PdfSourceLinks key={i} source={row} citation/>)}</div>
    {data.gold.length ? <>
      <p className={`trace-verdict ${data.gold_used===true?'verdict-good':'verdict-miss'}`}>{data.validation_text} {data.verdict}{data.gold.map(row=>` · ${row.source_file} p.${row.pdf_page}`)}</p>
      {data.gold_used===false && <section className="trace-diagnosis" aria-label="어디서 놓쳤나"><h4>어디서 놓쳤나</h4><p>{data.diagnosis.message}</p>
        <ol className="diagnosis-route">{data.diagnosis.stations.map((station,i)=><li key={i}>{station.survived?'●':'○'} {plain(station.kind)} · {station.rank ? `${station.rank}위` : station.recorded ? '정답 쪽 없음' : '기록 없음'}</li>)}</ol>
        {data.diagnosis.option && <Button onClick={()=>open(false)} busy={opening.busy}>놓친 역의 설정 바꿔 보기</Button>}
      </section>}
    </> : <p className="small faint">이 질문은 정답 데이터에 없어 맞았는지 판정하지 않아요.</p>}
    <p>전체 {data.seconds.toFixed(2)}초 · {data.gold.length?'근거 쪽을 눌러 원문과 대조해 보세요.':data.validation_text}</p>
    {data.error && <FriendlyError error={data.error}/>}
    <p className="human-config">{data.settings.join(' · ')}</p>
    <div className="actions trace-summary-actions"><Button className="btn btn-primary" busy={repeating.busy} onClick={repeat}>하나만 바꿔 다시 실험</Button><Button busy={opening.busy} onClick={()=>open(false)}>이 설정으로 단계별 작업 열기</Button><Button busy={opening.busy} disabled={!data.question || !data.config?.parse} onClick={()=>open(true)}>이 질문 다시 실행</Button>{runId && <RemoteResultTools kind="run" recordId={runId} showBadge={false}/>}</div>
    <Status error={opening.error || repeating.error}/>
    <details className="details-block"><summary>설정 해시·색인 ID 자세히</summary><pre className="code-box">{JSON.stringify({trace_id:traceId,config_hash:data.config_hash,index_version:data.index_version,config:data.config},null,2)}</pre><Button onClick={async()=>{await navigator.clipboard.writeText(JSON.stringify({trace_id:traceId,config_hash:data.config_hash,index_version:data.index_version,config:data.config},null,2));setCopied('복사했어요.');}}>설정 정보 복사</Button><span role="status">{copied}</span></details>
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
