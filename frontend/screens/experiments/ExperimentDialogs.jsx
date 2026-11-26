import { useSuggestedName } from "../../lib/suggest-name.js";
import { OptionExamples } from "../../components/OptionExamples.jsx";
import { OPTION_COPY } from "../../lib/option-copy.js";
import { operatorName } from "../../lib/help-copy.js";
import { Term } from "../../components/Glossary.jsx";
import { glossary } from "../../lib/glossary.js";
import { STARTERS, BUILTIN_CHOICES } from "../../lib/experiment-starters.js";
import { Checkbox, Field, FieldGrid, FieldNote, FieldSet, Radio, RadioGroup, Select, TextArea, TextInput } from "../../components/form.jsx";
/**
 * 새 실험: 평가셋 → 기준 A(팀 기본, 기존 실험, 기존 데이터) → (선택) 한 가지만 바꾼 B → 실행 전 기록.
 * 기존 데이터(공유 인덱스, 저장한 검색용 변환 결과)를 고르면 파싱, 청킹, 임베딩을 다시 하지 않는다.
 * B 는 단계 하나 또는 데이터 하나만 바꾼다 (한 번에 한 변수). 만들기 전에 서버가 실행 계획을 보여 준다.
 */
import { useEffect, useMemo, useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { SettingPicker } from "../../components/StageSettings.jsx";
import { Button, Status } from "../../components/ui.jsx";
import { api, useSession } from "../../lib/api.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { watchJob } from "../../lib/jobs.js";
import { STAGE_SETTING_LABELS } from "../../lib/labels.js";
import { datasets, datasetCatalog, operators, stageSettings } from "../../lib/resources.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { VersionPicker, versionSummary } from "../labs/CreateDialog.jsx";
import { ExperimentSelect } from "./ExperimentSelect.jsx";
import { WorkSelect } from "./WorkSelect.jsx";
import { WizardActions, isExperimentSubmit } from './WizardActions.jsx';

const VERSION_PAGE = 100;
const VERSION_PARALLEL = 4;
const PREVIEW_DELAY = 350;
const DATA = "data";
const DEFAULT = "default";
const OFFLINE = new Set(["parse", "chunking", "embed"]);
/** 서버(app/experiments/plans.py BASELINE_STAGES)가 팀 기본값을 꺼낼 수 있는 단계 */
const BASELINE_STAGES = new Set(["parse", "chunking", "embed", "answer", "query", "context", "prompt", "generation", "validation"]);
/** 저장된 데이터 버전의 설정을 고를 수 있는 단계 → /data/versions/{path} */
const VERSION_PATHS = { parse: "pdf", chunking: "chunking", embed: "embedding", retrieval: "search" };
const CHANGE_LABELS = { [DATA]: "데이터 (기존 인덱스, 저장 결과)", ...STAGE_SETTING_LABELS };

/**
 * 저장된 데이터 버전 전체: 첫 쪽에서 총 개수를 보고 나머지 쪽은 몇 개씩 묶어 함께 받는다
 * (차례로 받으면 늦게 열리고, 한꺼번에 다 보내면 서버에 요청이 몰린다).
 */
async function allVersions(path, signal) {
  const page = (offset) => api(`/data/versions/${path}`, { signal, query: { status: "done", offset, limit: VERSION_PAGE } });
  const first = await page(0);
  const pages = [first];
  const offsets = [];
  for (let offset = VERSION_PAGE; offset < first.total; offset += VERSION_PAGE) offsets.push(offset);
  for (let i = 0; i < offsets.length; i += VERSION_PARALLEL) {
    pages.push(...await Promise.all(offsets.slice(i, i + VERSION_PARALLEL).map(page)));
  }
  return pages.flatMap((result) => result.records);
}

const versionKey = (row) => `version:${JSON.stringify([row.kind, row.record_id, row.filename])}`;

/** 한 단계에서 고를 수 있는 값: 팀 기본  저장한 설정  (B 만) 저장된 데이터 버전의 설정 */
function useStageChoices(stage, { withVersions }) {
  const { data: catalog } = operators.use();
  const settings = stageSettings.use();
  const path = withVersions && VERSION_PATHS[stage];
  const versions = useAsync((signal) => allVersions(path, signal), [path], { enabled: Boolean(path), keep: false });
  const choices = useMemo(() => {
    if (!stage || stage === DATA) return [];
    const rows = (versions.data || []).filter((row) => stage === "retrieval"
      ? ["bm25", "dense", "hybrid"].includes(row.method) : Boolean(row[stage]));
    return [
      ...(BUILTIN_CHOICES[stage] || []),
      ...(BASELINE_STAGES.has(stage) ? [{ value: DEFAULT, name: "팀 기본 설정", body: null }] : []),
      ...(settings.data || []).filter((item) => item.stage === stage).map((item) => ({
        value: item.setting_id, name: item.name, body: item.setting_id,
        summary: stageSettingSummary(stage, item.config, catalog) })),
      ...rows.map((row) => ({ value: versionKey(row), name: `${row.alias} (저장 버전의 설정)`,
        summary: `${row.filename || row.question || ""}  ${row.version}`,
        body: { kind: row.kind, record_id: row.record_id, ...(row.filename && stage === "parse" ? { filename: row.filename } : {}) } })),
    ];
  }, [stage, versions.data, settings.data, catalog]);
  return { choices, loading: settings.loading || versions.loading, error: settings.error || versions.error };
}

/** 기존 데이터: 공유 인덱스 하나, 또는 저장한 검색용 변환 결과(문서마다 하나). value = { index } | { sources } | null */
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

function useDebounced(value, delay) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return settled;
}

function describeData(data) {
  if (data.kind === "build") return "문서부터 새로 준비해요. 같은 결과가 있으면 다시 써요.";
  const source = data.kind === "index" ? "이미 준비한 검색 색인" : `저장한 검색용 변환 결과 ${data.sources.length}개`;
  return `${source}  ${data.documents.join(", ")} (파싱, 청킹, 임베딩 생략)`;
}

/** 서버가 확인한 실행 계획: A 재사용 여부, A, B 데이터, B 에서 바뀌는 항목 */
function planValue(value) {
  if (value == null) return '사용 안 함';
  if (typeof value === 'string' && /^[\[{]/.test(value)) {
    try { return planValue(JSON.parse(value)); } catch { /* Shortened values are displayed as text. */ }
  }
  if (typeof value === 'boolean') return value ? '켜기' : '끄기';
  if (Array.isArray(value)) return value.map(planValue).join(', ') || '없음';
  if (typeof value === 'object') return value.op ? planValue(value.op) : Object.values(value).map(planValue).join(', ');
  return operatorName(String(value),String(value));
}
function PlanPreview({ preview, loading, error, missing }) {
  const { a, b } = preview || {};
  return <section id="exp-plan-preview" className="block form-stack experiment-plan-slot" aria-live="polite" aria-busy={loading}>
    <h3>실행 계획</h3>
    {missing ? <FieldNote>{missing}</FieldNote> : error ? <Status id="exp-plan-error" error={error}/> : !preview ? <p role="status">실행 계획을 확인하는 중이에요.</p> : <>
    <ul className="rows compact">
      <li>문항 {preview.questions}개</li>
      <li><strong>A</strong>  {a.reuse ? <>이전에 채점한 결과를 그대로 써요</> : "새로 실행"}
        <span className="small faint">  데이터: {describeData(a.data)}</span></li>
      {b && <li><strong>B</strong>  새로 실행<span className="small faint">  데이터: {describeData(b.data)}</span></li>}
    </ul>
    {b && <>
      <h4 className="sub-label">B에서 바뀌는 단계  {b.stages.map((stage) => CHANGE_LABELS[stage] || stage).join(", ")}</h4>
      <div className="table-wrap"><table className="data-table" aria-label="A와 B의 설정 차이">
        <thead><tr><th scope="col">항목</th><th scope="col">A</th><th scope="col">B</th></tr></thead>
        <tbody>{b.changes.map((change) => <tr key={change.path}>
          <td tabIndex={0} data-tip={change.path}>{OPTION_COPY[change.path.split(".").at(-1)]?.[0] || STAGE_SETTING_LABELS[change.path.split(".")[0]] || "바뀐 세부 설정"}</td><td>{planValue(change.a)}</td><td>{planValue(change.b)}</td>
        </tr>)}</tbody>
      </table></div>
    </>}
    {preview.notes.map((note) => <p key={note} className="notice">{note}</p>)}
    </>}
  </section>;
}

/** A 세부 설정 한 줄 (팀 기본에서 시작할 때만): 저장한 단계 설정으로 바꾼다 */
function AStagePicker({ stage, value, onChange }) {
  const { choices } = useStageChoices(stage, { withVersions: false });
  if (choices.length < 2) return null;
  return <SettingPicker id={`exp-a-${stage}`} label={`A ${STAGE_SETTING_LABELS[stage]} 설정`} choices={choices}
    value={value || DEFAULT} onChange={onChange} />;
}

/**
 * base: 이 실험에서 시작한다 (상세 화면의 '이 실험 기준으로 새 실험').
 * list: 실험 목록 (기준 실험 고르기)
 */
export function NewExperimentDialog({ list, base = null, workBase=null, initial = "chunks", close, created }) {
  const { data: names = [], error: datasetError } = datasets.use();
  const session = useSession();
  const [step,setStep] = useState(1);
  useEffect(() => { document.getElementById("exp-wizard-heading")?.focus(); }, [step]);
  const [suggestion,setSuggestion]=useState(typeof initial==='object'?initial:null);
  const [hypothesis,setHypothesis]=useState(base?.hypothesis || "");
  const starter = STARTERS[initial] || STARTERS.chunks;
  const {data:counts = []} = datasetCatalog.use();
  const baseQuestions = base?.notes?.questions;
  const [mode, setMode] = useState(baseQuestions ? "questions" : "dataset");
  const [dataset, setDataset] = useState(base && !baseQuestions ? base.dataset_name : "");
  const [questions, setQuestions] = useState((baseQuestions || []).join("\n"));
  const [start, setStart] = useState(workBase ? "work" : base ? "experiment" : "default");
  const [workId, setWorkId] = useState(workBase || "");
  const [baseId, setBaseId] = useState(base?.experiment_id || "");
  const [dataKind, setDataKind] = useState("build");
  const [data, setData] = useState(null);
  const [aStages, setAStages] = useState(base || workBase ? {} : { [starter.stage]: starter.a });
  const [compare, setCompare] = useState(true);
  const [stage, setStage] = useState(suggestion?.stage || starter.stage);
  const [experimentName, setExperimentName] = useSuggestedName([suggestion?.label || starter.label || "비교"], (list || []).map(item => item.name?.replace(/ · [AB]$/, "")));
  const [value, setValue] = useState(starter.b);
  const [bData, setBData] = useState(null);
  const [repeats, setRepeats] = useState(base?.notes?.repeats || 1);
  const [generate, setGenerate] = useState(Boolean(base?.notes?.generate));
  const [advanced, setAdvanced] = useState(false);
  const settings = stageSettings.use();
  const stageList = Object.keys(STAGE_SETTING_LABELS).filter((key) => key !== "answer" && (BASELINE_STAGES.has(key) || key in VERSION_PATHS
    || key===suggestion?.stage || settings.data?.some((item) => item.stage === key)));
  const bChoices = useStageChoices(stage, { withVersions: true });
  const chosenValue = suggestion ? {body:null,name:suggestion.label} : bChoices.choices.find((item) => item.value === value);

  // 기존 실험에서 시작하면 그 실험의 실행 전 기록(예상 결과, 반증 기준)을 채워 둔다
  const baseNote = useAsync((signal) => api(`/experiments/${encodeURIComponent(base.experiment_id)}/note`, { signal }),
    [base?.experiment_id], { enabled: Boolean(base) });
  const pre = baseNote.data?.note?.content || {};
  // 원래 기록을 받기 전에 쓴 내용이 받은 값으로 덮이지 않게, 받을 때까지는 읽기 전용으로 둔다
  const preLoading = Boolean(base) && baseNote.data === undefined && !baseNote.error;

  const selectedDataset = names.includes(dataset) ? dataset : names[0] || "";
  const lines = questions.split("\n").map((line) => line.trim()).filter(Boolean);
  const chooseBase = (id) => {
    setBaseId(id);
    const item = list.find((exp) => exp.experiment_id === id);
    if (item?.notes?.questions) {
      setMode("questions");
      setQuestions(item.notes.questions.join("\n"));
    } else if (item && names.includes(item.dataset_name)) {
      setMode("dataset");
      setDataset(item.dataset_name);
    }
  };
  const plan = {
    dataset: mode === "dataset" ? selectedDataset || null : null,
    questions: mode === "questions" ? lines : [],
    base_work: start === "work" ? workId || null : null,
    base_experiment: start === "experiment" ? baseId || null : null,
    data: start === "default" && dataKind === "existing" ? dataBody(data) : null,
    a: start === "default" ? Object.fromEntries(Object.entries(aStages)
      .filter(([key, choice]) => choice && choice !== DEFAULT && !(dataKind === "existing" && OFFLINE.has(key)))) : {},
    change: compare && stage ? (stage === DATA ? { stage, data: dataBody(bData) } : suggestion ? {stage,patch:suggestion.patch} : { stage, value: chosenValue?.body ?? null }) : null,
    repeats: Number(repeats) || 1, generate,
  };
  const missing = [
    !(plan.dataset || plan.questions.length) && (mode === "dataset" ? "평가셋을 고르세요." : "질문을 한 줄에 하나씩 입력하세요."),
    start === "experiment" && !baseId && "기준 실험을 고르세요.",
    start === "work" && !workId && "기준 작업을 고르세요.",
    start === "default" && dataKind === "existing" && !plan.data && "사용할 기존 데이터를 고르세요.",
    compare && !stage && "B에서 바꿀 한 가지를 고르세요.",
    compare && stage === DATA && !plan.change?.data && "B에서 쓸 데이터를 고르세요.",
    compare && stage && stage !== DATA && !chosenValue && "B에서 쓸 값을 고르세요.",
  ].filter(Boolean);
  const planKey = useDebounced(JSON.stringify(plan), PREVIEW_DELAY);
  const stale = planKey !== JSON.stringify(plan);
  // 입력이 멈춰 지연된 값이 지금 폼과 같아졌을 때만 확인한다. 아니면 폼이 막 완성된 순간 이전(미완성) 계획이 가서 422가 난다.
  const preview = useAsync((signal) => api("/experiments/plan/preview", { method: "POST", body: JSON.parse(planKey), signal }),
    [planKey], { enabled: !missing.length && !stale, keep: true });
  const ready = (!base || !compare || Boolean(preview.data?.b?.changes?.length)) && !missing.length && !stale && preview.data && !preview.error && !preview.loading;

  const [submit, state] = useAction(async (fields) => {
    const result = await api("/experiments/plan", { method: "POST", sendKey: true, body: {
      ...plan, name: fields.get("name").trim(), owner: session.profile?.display_name || "함께 타는 사람",
      purpose: fields.get("purpose").trim(), hypothesis: hypothesis.trim(),
      expected_result: fields.get("expected_result").trim(), falsification_criteria: fields.get("falsification_criteria").trim(),
    } });
    result.job_ids.forEach(watchJob);
    const [a, b] = result.experiments;
    if (b) created(b, a);
    else created(a);
  });

  const stepOneReady = (start !== 'work' || Boolean(workId)) && (start !== 'experiment' || Boolean(baseId))
    && (!compare || Boolean(stage && (stage === DATA ? bData : chosenValue)));
  const stepTwoReady = mode === 'questions' ? lines.length > 0 : Boolean(selectedDataset);
  function chooseStarter(key) {
    const selected = STARTERS[key]; setStage(selected.stage); setValue(selected.b);
    setSuggestion(null);setAStages(base?{}:{[selected.stage]:selected.a}); setCompare(true); setStart(base?'experiment':'default');
  }
  return <Modal id="exp-new-panel" open onClose={close} title={base ? `새 실험  ${base.name} 기준` : "새 실험"} as="form"
    initialFocus="#exp-wizard-heading" bodyProps={{ id:"exp-new-form", onSubmit:event => {
      event.preventDefault();
      if (isExperimentSubmit(event) && step === 3 && ready && !preLoading) submit(new FormData(event.currentTarget));
    } }} footer={<WizardActions {...{step,setStep,close,ready,preLoading}} canAdvance={step === 1 ? stepOneReady : stepTwoReady}
      busy={state.busy} compare={Boolean(plan.change)} />}>
    <div className="form-stack">
      <h3 id="exp-wizard-heading" tabIndex={-1}>{step}/3  {['무엇을 바꿔 볼까요','어떤 질문으로 채점할까요','확인하고 실행'][step-1]}</h3>
      <ol className="wizard-steps" aria-label="새 실험 단계">{['바꿀 한 가지','채점할 질문','확인하고 실행'].map((label,i) => <li key={label} aria-current={step === i+1 ? 'step' : undefined}>{i+1}. {label}</li>)}</ol>
      <section hidden={step !== 1} className="form-stack" aria-label="무엇을 바꿔 볼까요">

        <FieldSet legend="기준 A  어디에서 시작할까요?">
          <RadioGroup>
            <Radio name="exp-new-start" checked={start === 'default'} onChange={() => setStart('default')}>팀 기본 설정에서 시작</Radio>
            <Radio name="exp-new-start" checked={start === 'experiment'} onChange={() => setStart('experiment')}>기존 실험에서 시작</Radio>
            <Radio name="exp-new-start" checked={start === 'work'} onChange={() => setStart('work')}>단계별로 만들기 결과 사용</Radio>
          </RadioGroup>
          {start === 'work' && <WorkSelect value={workId} onChange={setWorkId} />}
          {start === 'experiment' && <ExperimentSelect id="exp-new-base" label="기준 실험" value={baseId} inline={false} emptyLabel="실험을 고르세요" onChange={chooseBase} list={list} dataset={plan.dataset} />}
        </FieldSet>

        {suggestion && <div className="notice"><strong>{suggestion.label}</strong><p>{suggestion.reason || '문서와 질문은 유지하고 이 옵션 하나만 바꿔요.'}</p><Button onClick={()=>setSuggestion(null)}>다른 옵션 고르기</Button></div>}
        <p>같은 질문에 설정 하나만 바꿔서 어느 쪽이 근거를 잘 찾는지 봐요. A는 먼저 써 볼 설정, B는 한 가지 바꾼 설정이에요.</p>

        <Field label="B에서 바꿀 한 가지"><Select id="exp-new-stage" value={stage} onChange={event => { const next=event.target.value; setSuggestion(null); setStage(next); setValue(BUILTIN_CHOICES[next]?.[1]?.value); setBData(null); setAStages(BUILTIN_CHOICES[next] ? {[next]:BUILTIN_CHOICES[next][0].body} : {}); }}>
          <option value="">고르세요</option><option value={DATA}>준비한 문서 조각 바꾸기</option>
          {stageList.map(key => <option key={key} value={key}>{STAGE_SETTING_LABELS[key]}  {glossary(key)?.effect}</option>)}
        </Select></Field>
        {stage && <p className="note">{glossary(stage)?.effect}</p>}
        {stage === DATA ? <DataPicker name="exp-new-b-data" label="B에서 쓸 준비한 문서 조각" value={bData} onChange={setBData} /> : stage && <SettingPicker id="exp-new-value" label={`B ${STAGE_SETTING_LABELS[stage]} 값`} choices={[{value:'',name:'고르세요'},...bChoices.choices]} value={value ?? ''} onChange={setValue} />}
        <Field label="왜 이 설정을 고르나요? 무엇이 좋아질 것 같나요? (선택)" note="한 문장을 권해요. 비워 두고 시작해도 돼요."><TextInput id="exp-new-hypothesis" name="hypothesis" value={hypothesis} onChange={event=>setHypothesis(event.target.value)} maxLength={2000} placeholder="예: 후보를 늘리면 빠뜨린 정답 근거를 더 찾을 거예요."/></Field>
        <Status error={bChoices.error} />
        {preview.data?.b?.changes?.length>1 && <p className="note" role="status">두 개 이상 바꾸면 무엇 때문에 달라졌는지 알기 어려워요. 가능하면 옵션 하나만 바꿔 보세요.</p>}
        {stage && stage !== DATA && <OptionExamples key={stage} stage={stage} workId={start === "work" ? workId : null} aSelection={start === 'default' && aStages[stage] && aStages[stage] !== DEFAULT ? aStages[stage] : null} bSelection={suggestion?null:chosenValue?.body} changed={suggestion?preview.data?.b?.stage_config:undefined} experimentId={start === "experiment" ? baseId : null} />}
      </section>
      <section hidden={step !== 2} className="form-stack" aria-label="어떤 질문으로 채점할까요">
        <p><Term name="dataset" />은 정답 쪽수가 정해진 질문 모음이에요. 두 설정에 같은 질문을 써요.</p>
        <RadioGroup><Radio name="exp-new-mode" checked={mode === 'dataset'} onChange={() => setMode('dataset')}>정답 쪽수가 있는 질문으로 채점</Radio><Radio name="exp-new-mode" checked={mode === 'questions'} onChange={() => setMode('questions')}>질문 직접 입력 (답변만 비교)</Radio></RadioGroup>
        {mode === 'dataset' ? <Field label="평가셋"><Select id="exp-new-dataset" value={selectedDataset} onChange={event => setDataset(event.target.value)}>{!names.length && <option value="">질문 모음이 없어요</option>}{names.map(name => <option key={name} value={name}>{name}  정답 쪽수가 정해진 질문 {counts.find(row => row.name === name)?.questions ?? '확인 중'}개</option>)}</Select></Field>
          : <Field label="질문  한 줄에 한 질문"><TextArea id="exp-new-questions" rows={4} value={questions} onChange={event => setQuestions(event.target.value)} placeholder="TS-05 오류가 뜨면 무엇을 확인하나요?" /></Field>}
      </section>
      <section hidden={step !== 3} className="form-stack" aria-label="확인하고 실행">
        <Field label="실험 이름"><TextInput id="exp-new-name" name="name" value={experimentName} onChange={event => setExperimentName(event.target.value)} /></Field>
        <p>내 닉네임으로 실행 기록을 남겨요. {session.profile?.display_name}</p>
        <PlanPreview missing={missing[0]} preview={missing.length || stale ? null : preview.data} loading={stale || preview.loading} error={preview.error} />
        <p className="note experiment-estimate">{preview.data ? <>예상 {Math.max(1,Math.ceil(preview.data.questions * Number(repeats) * (generate ? 4 : 1)/60))}~{Math.max(3,Math.ceil(preview.data.questions * Number(repeats) * (generate ? 12 : 3)/60))}분이에요. 문서를 새로 준비하거나 외부 모델을 쓰면 더 걸릴 수 있어요.</> : '실행 계획을 확인하면 예상 시간을 보여 드려요.'}</p>
        <div className="setting-summary-line"><p><strong>시작</strong> {start === 'work' ? '단계별로 만들기 결과' : start === 'experiment' ? '기존 실험' : '팀 기본 설정'}{start === 'default' && (dataKind === 'existing' ? '  준비한 조각 사용' : '  문서부터 준비')}  {compare ? 'B와 비교' : 'A만 실행'}  반복 {repeats}회  {generate ? '답도 비교' : '검색만 비교'}</p>
          <button type="button" className="btn btn-sm reveal-toggle" aria-expanded={advanced} aria-controls="exp-new-advanced" onClick={() => setAdvanced(value => !value)}>{advanced ? '접기' : '시작 설정 바꾸기'}</button></div>
        {advanced && <div id="exp-new-advanced" className="form-stack setting-change">
          {start === 'default' && <>
            <RadioGroup><Radio name="exp-new-data" checked={dataKind === 'build'} onChange={() => setDataKind('build')}>문서부터 준비하기</Radio><Radio name="exp-new-data" checked={dataKind === 'existing'} onChange={() => setDataKind('existing')}>이미 준비한 조각으로 시작하기</Radio></RadioGroup>
            {dataKind === 'existing' && <DataPicker name="exp-new-a-data" label="A에서 쓸 준비한 문서 조각" value={data} onChange={setData} />}
            <FieldGrid>{stageList.filter(key => !(dataKind === 'existing' && OFFLINE.has(key))).map(key => <AStagePicker key={key} stage={key} value={aStages[key]} onChange={choice => setAStages(prior => ({...prior,[key]:choice}))} />)}</FieldGrid>
          </>}
          <RadioGroup><Radio name="exp-new-compare" checked={compare} onChange={() => setCompare(true)}>B와 비교 (한 가지만 바꾸기)</Radio><Radio name="exp-new-compare" checked={!compare} onChange={() => setCompare(false)}>A만 실행</Radio></RadioGroup>
          <Field label="같은 질문을 반복할 횟수 (1~20, 추천 1)"><TextInput id="exp-new-repeats" type="number" min={1} max={20} value={repeats} onChange={event => setRepeats(event.target.value)} /></Field>
          <Checkbox id="exp-new-generate" checked={generate} onChange={event => setGenerate(event.target.checked)}>답도 써서 비교하기</Checkbox>
        </div>}
        <section className="form-stack experiment-intent" aria-label="목적과 예상 결과"><h4 className="sub-label">목적과 예상 결과 <span className="faint">,  적지 않아도 돼요</span></h4>
          <Field label="목적"><TextInput id="exp-new-purpose" name="purpose" defaultValue={base?.purpose || ''} placeholder="예: 오류 코드의 근거를 더 잘 찾고 싶어요" /></Field>

          <Field label="예상 결과"><TextArea id="exp-new-expected" key={`expected-${preLoading}`} name="expected_result" rows={2} maxLength={20000} defaultValue={pre.expected_result || ''} readOnly={preLoading} placeholder="예: B가 정답 질문을 5개 더 찾을 거예요" /></Field>
          <Field label="이 결과면 생각을 바꿀게요 (반증 기준)"><TextArea id="exp-new-falsification" key={`falsification-${preLoading}`} name="falsification_criteria" rows={2} maxLength={20000} defaultValue={pre.falsification_criteria || ''} readOnly={preLoading} placeholder="예: B의 정답 수가 같거나 줄면 생각을 바꿀게요" /></Field>
          <FieldNote>실행 전 기록은 실행을 시작하면 바꿀 수 없어요.</FieldNote>
        </section>
      </section>
      <Status id="exp-new-status" error={state.error || datasetError} />
    </div>
  </Modal>;
}
