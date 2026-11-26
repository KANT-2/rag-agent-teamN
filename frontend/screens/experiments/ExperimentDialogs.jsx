import { useEffect, useMemo, useState } from 'react';
import { useSuggestedName } from '../../lib/suggest-name.js';
import { Field, FieldSet, Radio, RadioGroup, Select, TextArea, TextInput, FieldNote } from '../../components/form.jsx';
import { Modal } from '../../components/Modal.jsx';
import { Button, LoadState, Status } from '../../components/ui.jsx';
import { WorkParamLayout } from '../../components/pipeline/ParamForm.jsx';
import { InvalidFieldsContext, useInvalidFields } from '../../lib/validity.js';
import { api, setOpenAIKey, setPersonalOpenAIConfigured, useSession, useWorkingOpenAIKey } from '../../lib/api.js';
import { useAction, useAsync } from '../../lib/hooks.js';
import { watchJob } from '../../lib/jobs.js';
import { operators, datasets, datasetCatalog } from '../../lib/resources.js';
import { fieldPathLabel, STAGE_SETTING_LABELS } from '../../lib/labels.js';
import { displayName } from '../../lib/format.js';
import { VersionPicker, versionSummary } from '../labs/CreateDialog.jsx';
import { StageEditor } from '../workbench/StageEditor.jsx';
import { ExperimentSelect } from './ExperimentSelect.jsx';
import { WorkSelect } from './WorkSelect.jsx';
import { WizardActions, isExperimentSubmit } from './WizardActions.jsx';

function DataPicker({ name, label, value, onChange }) {
  const selected = value?.index ? [value.index] : value?.sources || [];
  const same = (a, b) => a.kind === b.kind && a.record_id === b.record_id;
  const toggle = (record) => {
    if (record.kind === "index") {
      onChange(value?.index && same(value.index, record) ? null : { index: record });
      return;
    }
    const prior = value?.sources || [];
    const next = prior.some((item) => same(item, record)) ? prior.filter((item) => !same(item, record)) : [...prior, record];
    onChange(next.length ? { sources: next } : null);
  };
  return <div className="form-stack">
    <VersionPicker stage="embedding" label={label} name={name} placeholder="문서명, 모델 또는 버전" multiple
      selected={selected} onSelect={toggle} describe={(record) => ({
        title: record.kind === "index" ? `공유 인덱스  ${record.filename || "문서 정보 없음"}` : record.filename || "저장한 검색용 변환 결과",
        summary: versionSummary(record, record.model, record.vector_count != null && `${record.vector_count}개 벡터`) })} />
    <FieldNote>공유 인덱스는 하나만, 저장한 검색용 변환 결과는 평가셋의 문서마다 하나씩 고르세요.
      고른 데이터는 파싱, 청킹, 임베딩을 다시 하지 않고 그대로 써요.</FieldNote>
  </div>;
}

const dataBody = (value) => value?.index ? { index_version: value.index.record_id }
  : value?.sources ? { sources: value.sources.map(({ kind, record_id }) => ({ kind, record_id })) } : null;


const equal = (a,b) => JSON.stringify(a) === JSON.stringify(b);
const formatValue = value => value == null ? '사용 안 함' : typeof value === 'boolean' ? (value ? '켜기' : '끄기') : typeof value === 'object' ? JSON.stringify(value) : String(value);

export function NewExperimentDialog({ list, base = null, workBase = null, initial = null, close, created }) {
  const session = useSession();
  const hasPersonalKey = useWorkingOpenAIKey();
  const [keyDraft,setKeyDraft] = useState('');
  const [saveKey,keyState] = useAction(async () => {
    if (session.google_enabled) {
      await api('/personal-openai-key',{method:'PUT',body:{key:keyDraft.trim()}});
      setPersonalOpenAIConfigured(true);
    } else setOpenAIKey(keyDraft.trim());
    setKeyDraft('');
  });
  const {data:catalog, error:catalogError} = operators.use();
  const {data:names = [], error:datasetError} = datasets.use();
  const {data:counts = []} = datasetCatalog.use();
  const [step,setStep] = useState(1);
  const [start,setStart] = useState(workBase ? 'work' : base ? 'experiment' : 'default');
  const [workId,setWorkId] = useState(workBase || '');
  const [baseId,setBaseId] = useState(base?.experiment_id || '');
  const [data,setData] = useState(null);
  const [compare,setCompare] = useState(true);
  const [stage,setStage] = useState(typeof initial === 'object' && initial ? initial.stage : initial === 'search' ? 'dense' : initial === 'chunks' ? 'chunking' : 'dense');
  const [draft,setDraft] = useState(null);
  const [invalid,reportInvalid] = useInvalidFields();
  const [formError,setFormError] = useState('');
  const [mode,setMode] = useState(base?.notes?.questions ? 'questions' : 'dataset');
  const [dataset,setDataset] = useState(base?.dataset_name === '직접 입력' ? '' : base?.dataset_name || '');
  const [questions,setQuestions] = useState((base?.notes?.questions || []).join('\n'));
  const [generate,setGenerate] = useState(Boolean(base?.notes?.generate));
  const [repeats,setRepeats] = useState(base?.notes?.repeats || 1);
  const [memo,setMemo] = useState('');
  const [name,setName] = useSuggestedName(['새 실험'], (list || []).map(item => item.name));
  const choice = useMemo(() => ({base_work:start === 'work' ? workId || null : null,
    base_experiment:start === 'experiment' ? baseId || null : null, data:start === 'data' ? dataBody(data) : null}), [start,workId,baseId,data]);
  const sourceReady = start === 'default' || (start === 'work' && workId) || (start === 'experiment' && baseId) || (start === 'data' && choice.data);
  const baseline = useAsync(signal => api('/experiments/plan/base', {method:'POST',body:choice,signal}), [JSON.stringify(choice)], {enabled:Boolean(sourceReady),keep:false});
  const selectedStage = baseline.data?.workflow.find(item => item.key === stage);
  const bConfig = draft?.identity === baseline.data?.config_hash && draft?.stage === stage ? draft.config : selectedStage?.config;
  const changed = selectedStage && !equal(bConfig, selectedStage.config);
  useEffect(() => { document.getElementById('exp-wizard-heading')?.focus(); }, [step]);
  useEffect(() => {
    if (start !== 'experiment' || !baseline.data) return;
    const value = baseline.data;
    setMode(value.questions?.length ? 'questions' : 'dataset');
    setQuestions((value.questions || []).join('\n'));
    setDataset(value.dataset === '직접 입력' ? '' : value.dataset || '');
    setGenerate(Boolean(value.generate));
    setRepeats(value.repeats || 1);
  }, [baseline.data,start]);
  // Explicit recommendations change B only. A always remains the selected baseline.
  useEffect(() => {
    if (!baseline.data || !selectedStage || !initial) return;
    const config = structuredClone(selectedStage.config);
    if (typeof initial === 'object' && initial.patch) {
      if (initial.stage !== stage) return;
      const target = config.step || config;
      target.params = {...target.params,...initial.patch};
    } else if (initial === 'chunks' && stage === 'chunking') {
      const part = config.levels.at(-1).steps.find(item => item.op === 'recursive');
      if (part) part.params.size = part.params.size === 900 ? 400 : 900;
    } else return;
    setDraft({identity:baseline.data.config_hash,stage,config});
  }, [baseline.data,stage,initial]);
  const lines = questions.split('\n').map(line => line.trim()).filter(Boolean);
  const needsAnswer = mode === 'questions' || (compare && ['prompt','generation','validation'].includes(stage));
  const effectiveGenerate = needsAnswer || generate;
  const plan = { ...choice, base_config_hash:baseline.data?.config_hash,
    dataset:mode === 'dataset' ? dataset || null : null, questions:mode === 'questions' ? lines : [],
    change:compare && selectedStage ? {stage,config:bConfig} : null, repeats:Number(repeats) || 1,generate:effectiveGenerate };
  const questionReady = mode === 'questions' ? lines.length > 0 && lines.length <= 200 : Boolean(dataset);
  const valid = Boolean(baseline.data && questionReady && (!compare || changed) && !invalid && Number(repeats) >= 1 && Number(repeats) <= 20);
  const [settled,setSettled] = useState(null);
  const planKey = JSON.stringify(plan);
  useEffect(() => {const timer=setTimeout(() => setSettled(planKey),300);return () => clearTimeout(timer);},[planKey]);
  const preview = useAsync(signal => api('/experiments/plan/preview', {method:'POST',body:JSON.parse(settled),signal}), [settled], {enabled:step >= 2 && valid && settled === planKey,keep:false});
  const missingKey = preview.data?.requires_openai && !hasPersonalKey && !session.server_openai;
  const ready = Boolean(valid && preview.data && !preview.loading && !preview.error && !missingKey && settled === planKey && name.trim());
  const [submit,state] = useAction(async () => {
    const result = await api('/experiments/plan',{method:'POST',sendKey:true,body:{...plan,name:name.trim(),owner:session.profile?.display_name || '',hypothesis:memo.trim()}});
    result.job_ids.forEach(watchJob);
    created(result.experiments.at(-1), result.experiments.length > 1 ? result.experiments[0] : undefined);
  });
  const baselineSummary = <p className="experiment-baseline-summary">{displayName(baseline.data?.label)}{baseline.data && <span>{baseline.data.data.kind === 'build' ? '문서를 준비해 실행' : '저장된 데이터 사용'}</span>}</p>;
  return <Modal id="exp-new-panel" open onClose={close} title="새 실험" size="xl" as="form" initialFocus="#exp-wizard-heading"
    bodyProps={{id:'exp-new-form',onSubmit:event => {event.preventDefault();if(isExperimentSubmit(event) && step === 3 && ready)submit();}}}
    footer={<WizardActions step={step} setStep={next => {setFormError('');setStep(next);}} close={close} compare={compare}
      canAdvance={step === 1 ? Boolean(baseline.data) : ready} ready={ready} preLoading={false} busy={state.busy} />}>
    <div className="new-experiment-layout">
      <h3 id="exp-wizard-heading" tabIndex={-1}>{['기준 선택','변경값과 질문','확인하고 실행'][step-1]}</h3>
      <ol className="wizard-steps" aria-label="새 실험 단계">{['기준 선택','변경값과 질문','확인하고 실행'].map((label,i) => <li key={label} aria-current={step === i+1 ? 'step' : undefined}>{i+1}. {label}</li>)}</ol>
      {step === 1 && <div className="form-stack">
        <FieldSet legend="실험 방식"><RadioGroup>
          <Radio name="exp-new-compare" checked={compare} onChange={() => setCompare(true)}>A/B 비교</Radio>
          <Radio name="exp-new-compare" checked={!compare} onChange={() => setCompare(false)}>기준 설정만 실행</Radio>
        </RadioGroup></FieldSet>
        <FieldSet legend="기준 A"><RadioGroup>
          {[['default','팀 기본 설정'],['work','단계별로 만들기 결과 사용'],['experiment','기존 실험'],['data','준비된 데이터']].map(([key,label]) =>
            <Radio key={key} name="exp-new-start" checked={start === key} onChange={() => setStart(key)}>{label}</Radio>)}
        </RadioGroup></FieldSet>
        {start === 'work' && <WorkSelect value={workId} onChange={setWorkId} />}
        {start === 'experiment' && <ExperimentSelect id="exp-new-base" label="기준 실험" value={baseId} onChange={setBaseId} list={list} inline={false} emptyLabel="실험 선택" />}
        {start === 'data' && <DataPicker name="exp-new-a-data" label="기준 데이터" value={data} onChange={setData} />}
        <LoadState loading={baseline.loading} error={baseline.error} retry={baseline.reload}>기준 설정을 불러오는 중입니다.</LoadState>
        {baseline.data && baselineSummary}
      </div>}
      {step === 2 && <div className={`experiment-setup-columns${compare ? '' : ' single'}`}>
        {compare && <section className="experiment-setup-block"><h4>B에서 바꿀 설정</h4>{baselineSummary}
          <Field label="변경할 단계"><Select id="exp-new-stage" value={stage} onChange={event => {setStage(event.target.value);setDraft(null);setFormError('');}}>
            {(baseline.data?.workflow || []).map(item => <option key={item.key} value={item.key}>{STAGE_SETTING_LABELS[item.key]}</option>)}
          </Select></Field>
          <div className="experiment-b-editor"><InvalidFieldsContext.Provider value={reportInvalid}><WorkParamLayout.Provider value>
            {selectedStage && catalog && <StageEditor key={`${baseline.data.config_hash}:${stage}`} stage={selectedStage}
              workflow={baseline.data} catalog={catalog} value={bConfig} onError={setFormError}
              onChange={config => setDraft({identity:baseline.data.config_hash,stage,config})} />}
          </WorkParamLayout.Provider></InvalidFieldsContext.Provider></div>
          {!changed && <p className="note">현재 값은 A와 같습니다. 비교할 값을 변경하세요.</p>}
        </section>}
        <section className="experiment-setup-block"><h4>질문과 실행 범위</h4>
          <RadioGroup><Radio name="exp-new-mode" checked={mode === 'dataset'} onChange={() => setMode('dataset')}>평가셋으로 채점</Radio>
            <Radio name="exp-new-mode" checked={mode === 'questions'} onChange={() => setMode('questions')}>질문 직접 입력</Radio></RadioGroup>
          {mode === 'dataset' ? <Field label="평가셋"><Select id="exp-new-dataset" value={dataset} onChange={event => setDataset(event.target.value)}>
            <option value="">평가셋 선택</option>{names.map(item => <option key={item} value={item}>{item} ({counts.find(row => row.name === item)?.questions ?? '…'}문항)</option>)}
          </Select></Field> : <Field label="질문, 한 줄에 하나"><TextArea id="exp-new-questions" rows={5} maxLength={400000} value={questions} onChange={event => setQuestions(event.target.value)} /></Field>}
          {needsAnswer ? <p className="note">답변을 생성해 비교합니다.</p> : <FieldSet legend="실행 범위"><RadioGroup>
            <Radio name="exp-new-generate" checked={!generate} onChange={() => setGenerate(false)}>검색 평가만</Radio>
            <Radio name="exp-new-generate" checked={generate} onChange={() => setGenerate(true)}>답변까지 생성</Radio>
          </RadioGroup></FieldSet>}
          <Field label="반복 횟수"><TextInput id="exp-new-repeats" type="number" min={1} max={20} step={1} value={repeats} onChange={event => setRepeats(event.target.value)} /></Field>
          <LoadState loading={preview.loading}>실행 조건을 확인하는 중입니다.</LoadState>
          {missingKey && <div className="experiment-required-key">
            <p>이 설정은 OpenAI API 키가 필요합니다.</p>
            <Field label="OpenAI API 키"><TextInput type="password" autoComplete="off" maxLength={512} value={keyDraft} onChange={event => setKeyDraft(event.target.value)} /></Field>
            <Button disabled={!keyDraft.trim()} busy={keyState.busy} onClick={saveKey}>키 저장</Button>
            <Status error={keyState.error} />
          </div>}
          <Status error={preview.error || formError} />
        </section>
      </div>}
      {step === 3 && preview.data && <div className="form-stack">
        <Field label="실험 이름"><TextInput id="exp-new-name" name="name" maxLength={200} required value={name} onChange={event => setName(event.target.value)} /></Field>
        <section id="exp-plan-preview" className="experiment-plan-review">
          <h4>실행할 내용</h4>
          <dl className="facts"><div><dt>기준 A</dt><dd>{baseline.data.label}</dd></div><div><dt>질문</dt><dd>{preview.data.questions}문항, {repeats}회 반복</dd></div>
            <div><dt>실행 범위</dt><dd>{effectiveGenerate ? '답변까지 생성' : '검색 평가만'}</dd></div>
            <div><dt>A 결과</dt><dd>{preview.data.a.reuse ? '완료된 결과 재사용' : '새로 실행'}</dd></div></dl>
          {compare && <table className="data-table"><caption>A와 B의 차이</caption><thead><tr><th>항목</th><th>A 기준</th><th>B 변경</th></tr></thead>
            <tbody>{preview.data.b.changes.map(item => <tr key={item.path}><td>{fieldPathLabel(item.path,catalog)}</td><td>{formatValue(item.a)}</td><td>{formatValue(item.b)}</td></tr>)}</tbody></table>}
          <p>{preview.data.a.data.kind === 'build' ? 'A는 문서 준비부터 실행합니다.' : 'A는 저장된 데이터를 사용합니다.'} {compare && (preview.data.b.data.kind === 'build' ? 'B는 변경한 설정으로 데이터를 준비합니다.' : 'B도 저장된 데이터를 사용합니다.')}</p>
          {preview.data.notes.map(note => <p className="note" key={note}>{note}</p>)}
        </section>
        <Field label="실험 메모 (선택)"><TextArea rows={2} maxLength={2000} value={memo} onChange={event => setMemo(event.target.value)} /></Field>
      </div>}
      <Status id="exp-new-status" error={state.error || datasetError || catalogError} />
    </div>
  </Modal>;
}
