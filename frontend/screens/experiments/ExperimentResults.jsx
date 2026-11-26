import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';
import { useAction, useAsync } from '../../lib/hooks.js';
import { fmtRatio, fmtShort, displayName } from '../../lib/format.js';
import { changedFieldLines, statusLabel } from '../../lib/labels.js';
import { Field, Select } from '../../components/form.jsx';
import { SearchInput } from '../../components/SearchInput.jsx';
import { useSearchQuery } from '../../lib/search.js';
import { LoadState, Status, StatusTag, Track } from '../../components/ui.jsx';
import { PdfLink } from '../../components/previews.jsx';
import { sourcePages } from '../../lib/source-pages.js';
import { StageViews } from '../workbench/StageViews.jsx';
import { useResultRows } from '../workbench/use-result-rows.js';
import { href } from '../../lib/router.js';

const rank = (value,hasGold = true) => hasGold === false ? '정답 쪽 미지정' : value == null ? '정답 근거 없음' : `${value}위`;
const active = experiment => ['created','queued','running'].includes(experiment?.status);
const metricValue = (experiment,key) => ['hit@1','hit@5','mrr@10','page_ndcg@5'].includes(key) && experiment.summary?.n_retrieval_scored === 0 ? null : experiment.summary?.[key];

function SourceLinks({ source }) {
  return <div className="experiment-source"><span className="experiment-source-file">{source.source_file || '문서 미지정'}</span>
    <span className="prov-links">{sourcePages(source).map(page => <PdfLink key={page} file={source.source_file} page={page} label={`PDF ${page}쪽`} />)}</span>
  </div>;
}

export function ExperimentSummary({ experiment:a, comparison:b, jobs = [] }) {
  const summaries = [a,b].filter(Boolean);
  const comparable = !b || (a.dataset_version === b.dataset_version && a.dataset_name === b.dataset_name && a.notes?.repeats === b.notes?.repeats && a.notes?.generate === b.notes?.generate);
  const changes = b?.parent_experiment_id === a.experiment_id ? changedFieldLines(b.changed_fields) : [];
  return <section className="experiment-summary" id="exp-summary-grid">
    <div className={`experiment-arms${b ? '' : ' single'}`}>{summaries.map((experiment,i) => <section key={experiment.experiment_id}>
      <div className="block-head"><h3>{b ? i ? 'B 변경' : 'A 기준' : '실험'}</h3><StatusTag status={experiment.status} /></div>
      <strong>{displayName(experiment.name)}</strong>
      {jobs[i]?.progress?.message && active(experiment) && <p className="experiment-live-progress" role="status">{jobs[i].progress.message}</p>}
      {experiment.error && <p className="notice">{experiment.error}</p>}
      {jobs[i]?.status === 'failed' && !experiment.error && <p className="notice">{jobs[i].error}</p>}
    </section>)}</div>
    <dl className="experiment-conditions"><div><dt>평가 질문</dt><dd>{a.dataset_name}{a.summary?.n_questions != null && `, ${a.summary.n_questions}건`}</dd></div>
      <div><dt>실행 범위</dt><dd>{a.notes?.generate ? '답변까지 생성' : '검색 평가만'}</dd></div>
      <div><dt>반복</dt><dd>{a.notes?.repeats || 1}회</dd></div></dl>
    {!comparable && <p className="notice">질문 모음이나 실행 범위가 다릅니다. 점수를 같은 조건의 비교로 해석할 수 없습니다.</p>}
    {changes.length > 0 && <section className="experiment-change-summary"><h3>변경한 설정</h3><ul>{changes.map(line => <li key={line}>{line}</li>)}</ul></section>}
    <div className="experiment-scorecards" aria-label="핵심 결과">{[
      ['hit@5','정답 근거가 5위 안에 든 비율',v => v == null ? '미측정' : `${(v*100).toFixed(1)}%`],
      ['mrr@10','정답 근거 순위 점수 (10위까지)',v => v == null ? '미측정' : fmtRatio(v)],
      ['latency_avg_ms','평균 처리 시간',v => v == null ? '미측정' : fmtShort(v)],
    ].map(([key,label,format]) => <div key={key}><span>{label}</span><div className="experiment-metric-values">{summaries.map((experiment,i) => <div className="experiment-metric-arm" key={experiment.experiment_id}>
      <strong>{b ? `${i ? 'B' : 'A'} ` : ''}{format(metricValue(experiment,key))}</strong>
      {key === 'hit@5' && metricValue(experiment,key) != null && <Track className={i ? 'b' : ''} pct={experiment.summary[key]*100} />}
    </div>)}</div></div>)}</div>
    {summaries.some(experiment => experiment.summary?.n_errors) && <p className="notice">오류 문항이 있습니다. 성공한 문항만 계산한 검색 비율과 전체 시도 결과를 구분해 확인하세요.</p>}
  </section>;
}

function MoreQuestions({ paging, root }) {
  const ref = useRef(null);
  useEffect(() => {
    if (!paging.more || paging.busy || paging.error || !ref.current) return;
    const observer = new IntersectionObserver(entries => { if (entries.some(item => item.isIntersecting)) paging.load(); }, {root:root.current,rootMargin:'0px 0px 100px 0px'});
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [paging.more,paging.busy,paging.error,paging.load,root]);
  return <li ref={ref} className="experiment-more"><LoadState loading={paging.busy} error={paging.error} retry={paging.load}>다음 문항을 불러오는 중입니다.</LoadState></li>;
}

function ArmResult({ experiment, item, label, view, changed }) {
  const detail = useAsync(signal => api(`/experiments/${experiment.experiment_id}/results/${item.run_id}`,{signal}),
    [experiment.experiment_id,item?.run_id],{enabled:Boolean(item?.run_id),keep:false});
  const result = detail.data;
  const [judge,state] = useAction(async value => {
    const correct = value === '' ? null : value === 'true';
    await api(`/experiments/${experiment.experiment_id}/judgements`,{method:'POST',body:{run_id:item.run_id,correct}});
    changed?.();
    return {correct};
  });
  const current = state.result ? state.result.correct : result?.answer_correct;
  return <section className="experiment-answer-arm">
    <h4>{label} <span>{displayName(experiment.name)}</span></h4>
    {!item && <p className="empty">이 문항의 결과가 아직 없습니다.</p>}
    <LoadState loading={detail.loading} error={detail.error} retry={detail.reload}>문항 결과를 불러오는 중입니다.</LoadState>
    {result && <>
      {result.error && <p className="notice">{result.error}</p>}
      {view === 'answer' && <>
        <p className="comparison-answer">{result.answer || result.final_answer || (experiment.notes?.generate ? '답변 본문이 없습니다.' : '검색만 실행한 실험입니다.')}</p>
        {result.answer && <Field label="답변 판정"><Select value={current == null ? '' : String(current)} disabled={state.busy} onChange={event => judge(event.target.value)}>
          <option value="">미판정</option><option value="true">정답</option><option value="false">오답</option>
        </Select></Field>}
        <Status error={state.error} />
      </>}
      {view === 'search' && <>
        <p>정답 근거 순위: <strong>{rank(result.first_gold_rank,result.has_gold)}</strong></p>
        {result.gold_pages?.length > 0 && <section className="experiment-gold"><h5>평가셋의 정답 근거</h5>{result.gold_pages.map(([source_file,page],i) => <SourceLinks key={i} source={{source_file,pdf_pages:[page]}} />)}</section>}
        <ol className="experiment-evidence">{(result.retrieved || []).map((source,i) => {
          const gold = result.gold_pages?.some(([file,page]) => file === source.source_file && sourcePages(source).includes(page));
          return <li key={i} className={gold ? 'is-gold' : undefined}><strong>{source.rank || i+1}위</strong><div><SourceLinks source={source} />{gold && <span className="experiment-gold-label">정답 근거</span>}</div></li>;
        })}</ol>
        {!result.retrieved?.length && <p className="empty">검색 결과가 없습니다.</p>}
      </>}
      {view === 'info' && <dl className="facts"><div><dt>처리 시간</dt><dd>{fmtShort(result.latency_ms)}</dd></div>
        <div><dt>입력 / 출력 토큰</dt><dd>{result.input_tokens ?? 0} / {result.output_tokens ?? 0}</dd></div>
        <div><dt>인용 검사</dt><dd>{result.validation_status ? statusLabel(result.validation_status) : '미실행'}</dd></div>
        {result.trace_id && <div><dt>실행 기록</dt><dd><a href={href('traces',{trace:result.trace_id,source:'all'})}>실행 기록 열기</a></dd></div>}
      </dl>}
    </>}
  </section>;
}

export function ExperimentResultViewer({ experiment:a, comparison:b, changed, revision }) {
  const search = useSearchQuery({syncURL:false});
  const [filter,setFilter] = useState('all');
  const [selected,select] = useState(null);
  const [view,setView] = useState('answer');
  const list = useRef(null);
  const query = {comparison:b?.experiment_id,search:search.query,view:filter};
  const queryKey = JSON.stringify(query);
  const request = useAsync(signal => api(`/experiments/${a.experiment_id}/results`,{signal,query}),
    [a.experiment_id,a.active_attempt,a.status,b?.active_attempt,b?.status,queryKey,revision],{keep:true});
  const load = useCallback(async (record,offset,signal) => api(`/experiments/${a.experiment_id}/results`,{signal,query:{...JSON.parse(queryKey),offset}}),[a.experiment_id,queryKey]);
  const paging = useResultRows(request.data,load);
  const rows = paging.data?.rows || [];
  const selectedRow = rows.find(row => row.key === selected) || rows[0];
  const generate = a.notes?.generate || b?.notes?.generate;
  const tabs = [...(generate ? [{key:'answer',label:'답변'}] : []),{key:'search',label:'검색 근거'},{key:'info',label:'실행 정보'}];
  const activeView = tabs.some(tab => tab.key === view) ? view : 'search';
  return <section id="exp-results-wrap" className="experiment-result-viewer">
    <div className="block-head"><h3>문항별 결과</h3><span>{paging.data?.total ?? 0}문항</span></div>
    <div className="experiment-result-tools">
      <SearchInput search={search} placeholder="질문 검색" aria-label="결과 질문 검색" />
      <Field label="문항 보기" inline><Select value={filter} onChange={event => setFilter(event.target.value)}>
        <option value="all">전체</option>{b && <><option value="changed">순위가 달라진 문항</option><option value="improved">B에서 개선</option><option value="regressed">B에서 악화</option></>}
        <option value="errors">실행 오류</option>{generate && <option value="unjudged">답변 미판정</option>}
      </Select></Field>
    </div>
    <LoadState loading={request.loading} error={request.error} retry={request.reload}>문항 목록을 불러오는 중입니다.</LoadState>
    <div className="experiment-question-layout">
      <ol className="experiment-question-list" aria-label="실험 문항 목록" ref={list}>{rows.map((row,i) => <li key={row.key}>
        <button type="button" aria-pressed={row.key === selectedRow?.key} onClick={() => select(row.key)}>
          <strong>{i+1}. {row.question}</strong>
          <span>{(a.notes?.repeats || 1) > 1 && `${row.repeat+1}회차  `}{b ? 'A ' : ''}{row.a ? rank(row.a.first_gold_rank,row.a.has_gold) : '미완료'}{b && ` / B ${row.b ? rank(row.b.first_gold_rank,row.b.has_gold) : '미완료'}`}</span>
          {(row.a?.error || row.b?.error) && <span className="error">실행 오류</span>}
        </button>
      </li>)}{paging.more && <MoreQuestions paging={paging} root={list} />}</ol>
      <div className="experiment-selected-question">
        {selectedRow ? <>
          <h3>{selectedRow.question}</h3>
          <StageViews label="문항 결과 보기" items={tabs} value={activeView} onChange={setView}>
            <div className={`experiment-answer-pair${b ? '' : ' single'}`}>
              <ArmResult key={selectedRow.a?.run_id || 'a-empty'} experiment={a} item={selectedRow.a} label={b ? 'A 기준' : '실행 결과'} view={activeView} changed={changed} />
              {b && <ArmResult key={selectedRow.b?.run_id || 'b-empty'} experiment={b} item={selectedRow.b} label="B 변경" view={activeView} changed={changed} />}
            </div>
          </StageViews>
        </> : !request.loading && <p className="empty">{active(a) || active(b) ? '완료된 문항부터 결과가 표시됩니다.' : '조건에 맞는 문항 결과가 없습니다.'}</p>}
      </div>
    </div>
  </section>;
}

export function ExperimentMeasurements({ experiment:a, comparison:b }) {
  const items = [['hit@1','정답 근거 1위'],['hit@5','정답 근거 5위 안'],['mrr@10','MRR@10'],['page_ndcg@5','정답 쪽 순위'],['error_rate','오류 비율'],['latency_avg_ms','평균 처리 시간'],['latency_p95_ms','처리 시간 95백분위']];
  return <section className="experiment-measurements"><h3>측정값</h3><table className="data-table"><thead><tr><th>지표</th><th>{b ? 'A 기준' : '측정값'}</th>{b && <th>B 변경</th>}</tr></thead>
    <tbody>{items.map(([key,label]) => <tr key={key}><th>{label}</th>{[a,b].filter(Boolean).map(exp => <td key={exp.experiment_id}>{metricValue(exp,key) == null ? '미측정' : key.startsWith('latency') ? fmtShort(exp.summary[key]) : fmtRatio(exp.summary[key])}</td>)}</tr>)}</tbody></table>
    {[a,b].filter(Boolean).map(exp => <p className="small faint" key={exp.experiment_id}>{displayName(exp.name)}: 오류 {exp.summary?.n_errors || 0}건, 채점 문항 {exp.summary?.n_retrieval_scored ?? 0}건. 캐시 {exp.summary?.cache_enabled === false ? '사용 안 함' : '사용'}.</p>)}
  </section>;
}
