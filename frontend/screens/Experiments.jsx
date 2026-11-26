import { useEffect, useState } from 'react';
import { NewExperimentDialog } from './experiments/ExperimentDialogs.jsx';
import { ComparisonOverview, comparisonRows } from './experiments/ComparisonOverview.jsx';
import { ExperimentSelect } from './experiments/ExperimentSelect.jsx';
import { ExperimentSummary, ExperimentResultViewer, ExperimentMeasurements } from './experiments/ExperimentResults.jsx';
import { ExperimentNote } from './experiments/ExperimentNotes.jsx';
import { ExperimentSettings } from './experiments/ExperimentSettings.jsx';
import { RenameButton } from '../components/RenameButton.jsx';
import { RemoteResultTools } from '../components/remote-sync/RemoteSync.jsx';
import { StageViews } from './workbench/StageViews.jsx';
import { api } from '../lib/api.js';
import { experiments, indexes } from '../lib/resources.js';
import { useAction, useAsync } from '../lib/hooks.js';
import { useJobs } from '../lib/jobs.js';
import { displayName, creatorLabel, fmtTime } from '../lib/format.js';
import { useRoute, setRouteParams } from '../lib/router.js';
import { useSearchQuery } from '../lib/search.js';
import { Button, LoadState, ScreenTitle, Status } from '../components/ui.jsx';

function ExperimentRecord({ experiment, list, active }) {
  const [version,setVersion] = useState(0);
  const request = useAsync(signal => api(`/experiments/${experiment.experiment_id}/note`,{signal}),[experiment.experiment_id,version],{keep:false});
  const results = useAsync(signal => api(`/experiments/${experiment.experiment_id}`,{signal}),[experiment.experiment_id,version],{keep:false});
  const available = indexes.use();
  return <ExperimentNote key={experiment.experiment_id} request={request} experiment={experiment} results={results.data?.results || []}
    list={list} indexes={available.data || []} revision={version} visible={active} onSaved={() => setVersion(value => value+1)} />;
}

export function Experiments({ active }) {
  const {params} = useRoute();
  const list = experiments.use();
  const records = list.data || [];
  const search = useSearchQuery({active});
  const id = params.get('exp');
  const [tab,setTab] = useState('results');
  const [overviewTab,setOverviewTab] = useState('experiments');
  const legacy = useAsync(signal => api('/experiments/work-comparisons',{signal}),[],{enabled:active && !id && overviewTab === 'work'});
  const [dialog,setDialog] = useState(null);
  const [revision,setRevision] = useState(0);
  const {finished} = useJobs();
  const detail = useAsync(signal => api(`/experiments/${encodeURIComponent(id)}`,{signal,query:{include_results:false}}),[id,finished],{enabled:Boolean(active && id),keep:true});
  const data = detail.data?.experiment.experiment_id === id ? detail.data : null;
  const cmpParam = params.get('cmp');
  const comparisonId = cmpParam === 'none' ? null : cmpParam || data?.experiment.notes?.comparison?.peer;
  const compare = useAsync(signal => api(`/experiments/${encodeURIComponent(comparisonId)}`,{signal,query:{include_results:false}}),[comparisonId,finished],{enabled:Boolean(active && comparisonId && comparisonId !== id),keep:true});
  const other = comparisonId !== id && compare.data?.experiment.experiment_id === comparisonId ? compare.data : null;
  const pair = data && other && data.experiment.notes?.comparison?.peer === other.experiment.experiment_id && data.experiment.notes.comparison.position === 1 ? [other,data] : [data,other];
  const a = pair[0]?.experiment,b = pair[1]?.experiment;
  const busy = [data,other].some(item => item && ['queued','running'].includes(item.experiment.status));
  useEffect(() => {
    if (!active || !busy) return;
    const timer = setTimeout(() => {detail.reload();compare.reload();},2500);
    return () => clearTimeout(timer);
  },[active,busy,data,other,detail.reload,compare.reload]);
  const repeat = useAsync(signal => api(`/experiments/${encodeURIComponent(params.get('base'))}`,{signal,query:{include_results:false}}),[params.get('base')],{enabled:active && params.get('new') === 'repeat' && Boolean(params.get('base'))});
  useEffect(() => {
    if (!active || !params.get('new')) return;
    if (params.get('new') === 'repeat' && !repeat.data) return;
    setDialog({base:params.get('new') === 'repeat' ? repeat.data.experiment : null,workBase:params.get('work'),initial:params.get('new') === 'repeat' ? null : params.get('new')});
    setRouteParams({new:null,work:null,base:null});
  },[active,params.get('new'),repeat.data]);
  useEffect(() => {setTab('results');},[id,comparisonId]);
  function choose(exp,cmp) {setRouteParams({exp,cmp:cmp === '' ? 'none' : cmp || null});}
  function reload() {setRevision(value => value+1);experiments.reload();detail.reload();compare.reload();}
  function created(exp,cmp) {setDialog(null);search.clear();choose(exp,cmp);reload();}
  const [resume,resuming] = useAction(async () => {
    await api(`/experiments/${id}/continue-comparison`,{method:'POST',sendKey:true});reload();
  });
  return <section id="view-experiments" className="view-section">
    <header className="page-head"><div><div className="experiment-title-row"><ScreenTitle id={id ? 'exp-detail-title' : undefined}>{data ? displayName(data.experiment.name) : '실험'}</ScreenTitle>
      {data && <RenameButton label="실험" name={data.experiment.name} path={`/experiments/${id}/name`} maxLength={200} onSaved={reload} />}</div>
      <p>{data ? `${creatorLabel(data.experiment)}  ${fmtTime(data.experiment.created_at)}` : '같은 질문으로 설정의 차이를 확인합니다.'}</p></div>
      <div className="actions">{id && <Button onClick={() => choose(null,'')}>실험 목록</Button>}
        {!id && <Button id="exp-refresh" className="btn btn-quiet" onClick={reload}>새로고침</Button>}
        {data && <Button id="exp-clone-btn" onClick={() => setDialog({base:data.experiment})}>이 설정으로 새 실험</Button>}
        {!id && <Button id="exp-new" className="btn btn-primary" onClick={() => setDialog({})}>새 실험</Button>}</div>
    </header>
    {!id && <StageViews label="비교 목록" items={[{key:'experiments',label:'실험'},{key:'work',label:'단계별 작업에서 한 비교'}]} value={overviewTab} onChange={setOverviewTab}>
      <LoadState loading={overviewTab === 'work' ? legacy.loading : list.loading} error={overviewTab === 'work' ? legacy.error : list.error} retry={overviewTab === 'work' ? legacy.reload : experiments.reload}>목록을 불러오는 중입니다.</LoadState>
      <ComparisonOverview rows={overviewTab === 'work' ? comparisonRows([],legacy.data || []) : comparisonRows(records,[])} search={search}
        ready={overviewTab === 'work' ? !legacy.loading : !list.loading} onOpen={({exp,cmp}) => choose(exp,cmp)} onRescore={workBase => setDialog({workBase})} />
    </StageViews>}
    {id && <>
      <LoadState loading={detail.loading && !data} error={detail.error} retry={detail.reload}>실험을 불러오는 중입니다.</LoadState>
      {data && <>
        <div className="experiment-comparison-select"><ExperimentSelect id="exp-compare-select" label="함께 비교할 실험" value={comparisonId || ''} list={records} base={data.experiment}
          onChange={value => choose(id,value)} emptyLabel="단독 결과 보기" />
          <LoadState loading={compare.loading} error={compare.error} retry={compare.reload}>비교할 실험을 불러오는 중입니다.</LoadState>
        </div>
        {data.experiment.status === 'created' && data.experiment.notes?.comparison?.browser_key && <div className="actions"><Button busy={resuming.busy} onClick={resume}>실행 재개</Button><Status error={resuming.error}/></div>}
        {a && <>
          <ExperimentSummary experiment={a} comparison={b} jobs={[pair[0]?.job,pair[1]?.job]} />
          <StageViews label="실험 보기" items={[{key:'results',label:'문항별 결과'},{key:'measurements',label:'측정값'},{key:'settings',label:'전체 설정'},{key:'notes',label:'기록'}]} value={tab} onChange={setTab}>
            {tab === 'results' && <ExperimentResultViewer key={`${a.experiment_id}:${b?.experiment_id}`} experiment={a} comparison={b} changed={reload} revision={`${revision}:${pair[0]?.job?.updated_at}:${pair[1]?.job?.updated_at}`} />}
            {tab === 'measurements' && <ExperimentMeasurements experiment={a} comparison={b} />}
            {tab === 'settings' && <section className="experiment-full-config"><ExperimentSettings experiment={data.experiment} />
              <RemoteResultTools kind="experiment" recordId={data.experiment.experiment_id} provenance={data.experiment.provenance || null} score />
            </section>}
            {tab === 'notes' && <ExperimentRecord experiment={data.experiment} list={records} active={active} />}
          </StageViews>
        </>}
      </>}
    </>}
    {dialog && <NewExperimentDialog list={records} {...dialog} close={() => setDialog(null)} created={created} />}
  </section>;
}
