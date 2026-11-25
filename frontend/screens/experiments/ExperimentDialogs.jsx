/**
 * 새 실험: 평가셋 → 기준 A(팀 기본·기존 실험, 기존 데이터) → (선택) 한 가지만 바꾼 B → 실행 전 기록.
 * 기존 데이터(공유 인덱스·저장한 임베딩 결과)를 고르면 파싱·청킹·임베딩을 다시 하지 않는다.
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
import { datasets, operators, stageSettings } from "../../lib/resources.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { VersionPicker, versionSummary } from "../labs/CreateDialog.jsx";
import { ExperimentSelect } from "./ExperimentSelect.jsx";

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
const CHANGE_LABELS = { [DATA]: "데이터 (기존 인덱스·저장 결과)", ...STAGE_SETTING_LABELS };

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

/** 한 단계에서 고를 수 있는 값: 팀 기본 · 저장한 설정 · (B 만) 저장된 데이터 버전의 설정 */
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
      ...(BASELINE_STAGES.has(stage) ? [{ value: DEFAULT, name: "팀 기본 설정", body: null }] : []),
      ...(settings.data || []).filter((item) => item.stage === stage).map((item) => ({
        value: item.setting_id, name: item.name, body: item.setting_id,
        summary: stageSettingSummary(stage, item.config, catalog) })),
      ...rows.map((row) => ({ value: versionKey(row), name: `${row.alias} (저장 버전의 설정)`,
        summary: `${row.filename || row.question || ""} · ${row.version}`,
        body: { kind: row.kind, record_id: row.record_id, ...(row.filename && stage === "parse" ? { filename: row.filename } : {}) } })),
    ];
  }, [stage, versions.data, settings.data, catalog]);
  return { choices, loading: settings.loading || versions.loading, error: settings.error || versions.error };
}

/** 기존 데이터: 공유 인덱스 하나, 또는 저장한 임베딩 결과(문서마다 하나). value = { index } | { sources } | null */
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
        title: record.kind === "index" ? `공유 인덱스 · ${record.filename || "문서 정보 없음"}` : record.filename || "저장한 임베딩 결과",
        summary: versionSummary(record, record.model, record.vector_count != null && `${record.vector_count}개 벡터`) })} />
    <p className="field-note">공유 인덱스는 하나만, 저장한 임베딩 결과는 평가셋의 문서마다 하나씩 고르세요.
      고른 데이터는 파싱·청킹·임베딩을 다시 하지 않고 그대로 씁니다.</p>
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
  if (data.kind === "build") return "설정대로 새로 만듦 (같은 설정의 인덱스가 있으면 재사용)";
  const source = data.kind === "index" ? `기존 인덱스 ${data.index_version}` : `저장한 임베딩 결과 ${data.sources.length}개`;
  return `${source} · ${data.documents.join(", ")} (파싱·청킹·임베딩 생략)`;
}

/** 서버가 확인한 실행 계획: A 재사용 여부, A·B 데이터, B 에서 바뀌는 항목 */
function PlanPreview({ preview, loading, error }) {
  if (error) return <Status id="exp-plan-error" error={error} />;
  if (!preview) return loading ? <Status loading>실행 계획을 확인하는 중입니다.</Status> : null;
  const { a, b } = preview;
  return <section id="exp-plan-preview" className="block form-stack" aria-live="polite" aria-busy={loading}>
    <h3>실행 계획</h3>
    <ul className="rows compact">
      <li>문항 {preview.questions}개</li>
      <li><strong>A</strong> · {a.reuse ? <>기존 결과를 그대로 씁니다 (<code>{a.reuse}</code>, 다시 실행하지 않음)</> : "새로 실행"}
        <span className="small faint"> · 데이터: {describeData(a.data)}</span></li>
      {b && <li><strong>B</strong> · 새로 실행<span className="small faint"> · 데이터: {describeData(b.data)}</span></li>}
    </ul>
    {b && <>
      <h4 className="sub-label">B에서 바뀌는 단계 · {b.stages.map((stage) => CHANGE_LABELS[stage] || stage).join(", ")}</h4>
      <div className="table-wrap"><table className="data-table" aria-label="A와 B의 설정 차이">
        <thead><tr><th scope="col">항목</th><th scope="col">A</th><th scope="col">B</th></tr></thead>
        <tbody>{b.changes.map((change) => <tr key={change.path}>
          <td><code>{change.path}</code></td><td>{String(change.a ?? "없음")}</td><td>{String(change.b ?? "없음")}</td>
        </tr>)}</tbody>
      </table></div>
    </>}
    {preview.notes.map((note) => <p key={note} className="notice">{note}</p>)}
  </section>;
}

function Choice({ name, value, current, onChange, children }) {
  return <label className="checkbox-label"><input type="radio" name={name} checked={current === value}
    onChange={() => onChange(value)} />{children}</label>;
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
export function NewExperimentDialog({ list, base = null, close, created }) {
  const { data: names = [], error: datasetError } = datasets.use();
  const session = useSession();
  const baseQuestions = base?.notes?.questions;
  const [mode, setMode] = useState(baseQuestions ? "questions" : "dataset");
  const [dataset, setDataset] = useState(base && !baseQuestions ? base.dataset_name : "");
  const [questions, setQuestions] = useState((baseQuestions || []).join("\n"));
  const [start, setStart] = useState(base ? "experiment" : "default");
  const [baseId, setBaseId] = useState(base?.experiment_id || "");
  const [dataKind, setDataKind] = useState("build");
  const [data, setData] = useState(null);
  const [aStages, setAStages] = useState({});
  const [compare, setCompare] = useState(!base);
  const [stage, setStage] = useState("");
  const [value, setValue] = useState(undefined);
  const [bData, setBData] = useState(null);
  const [repeats, setRepeats] = useState(base?.notes?.repeats || 1);
  const [generate, setGenerate] = useState(Boolean(base?.notes?.generate));
  const settings = stageSettings.use();
  const stageList = Object.keys(STAGE_SETTING_LABELS).filter((key) => BASELINE_STAGES.has(key) || key in VERSION_PATHS
    || settings.data?.some((item) => item.stage === key));
  const bChoices = useStageChoices(stage, { withVersions: true });
  const chosenValue = bChoices.choices.find((item) => item.value === value);

  // 기존 실험에서 시작하면 그 실험의 실행 전 기록(예상 결과·반증 기준)을 채워 둔다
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
    base_experiment: start === "experiment" ? baseId || null : null,
    data: start === "default" && dataKind === "existing" ? dataBody(data) : null,
    a: start === "default" ? Object.fromEntries(Object.entries(aStages)
      .filter(([key, choice]) => choice && choice !== DEFAULT && !(dataKind === "existing" && OFFLINE.has(key)))) : {},
    change: compare && stage ? (stage === DATA ? { stage, data: dataBody(bData) } : { stage, value: chosenValue?.body ?? null }) : null,
    repeats: Number(repeats) || 1, generate,
  };
  const missing = [
    !(plan.dataset || plan.questions.length) && (mode === "dataset" ? "평가셋을 고르세요." : "질문을 한 줄에 하나씩 입력하세요."),
    start === "experiment" && !baseId && "기준 실험을 고르세요.",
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
  const ready = !missing.length && !stale && preview.data && !preview.error && !preview.loading;

  const [submit, state] = useAction(async (fields) => {
    const result = await api("/experiments/plan", { method: "POST", sendKey: true, body: {
      ...plan, name: fields.get("name").trim(), owner: fields.get("owner")?.trim() || "",
      purpose: fields.get("purpose").trim(), hypothesis: fields.get("hypothesis").trim(),
      expected_result: fields.get("expected_result").trim(), falsification_criteria: fields.get("falsification_criteria").trim(),
    } });
    result.job_ids.forEach(watchJob);
    const [a, b] = result.experiments;
    if (b) created(b, a);
    else created(a);
  });

  return <Modal id="exp-new-panel" open onClose={close} title={base ? `새 실험 · ${base.name} 기준` : "새 실험"} as="form"
    initialFocus="#exp-new-name" bodyProps={{ id: "exp-new-form", onSubmit: (event) => {
      event.preventDefault();
      if (ready && !preLoading) submit(new FormData(event.currentTarget));
    } }}
    footer={<><Button className="btn btn-quiet" onClick={close}>취소</Button>
      <Button id="exp-new-submit" type="submit" form="exp-new-form" className="btn btn-primary" busy={state.busy}
        disabled={!ready || preLoading} data-tip={missing[0]}>{plan.change ? "A/B 실행" : "실행"}</Button></>}>
    <div className="form-stack">
      <div className="field-grid">
        <label className="field">실험 이름<input id="exp-new-name" name="name" placeholder="비우면 평가셋과 바꾼 단계로 이름을 짓습니다" /></label>
        {!session.google_user && <label className="field">담당자<input id="exp-new-owner" name="owner" defaultValue={base?.owner || "web"} /></label>}
      </div>

      <fieldset className="form-stack">
        <legend className="sub-label">1. 무엇으로 평가할까요</legend>
        <div className="actions">
          <Choice name="exp-new-mode" value="dataset" current={mode} onChange={setMode}>평가셋 (정답 쪽으로 Hit@5·MRR 계산)</Choice>
          <Choice name="exp-new-mode" value="questions" current={mode} onChange={setMode}>질문 직접 입력 (답변만 비교)</Choice>
        </div>
        {mode === "dataset" ? <label className="field">평가셋<select id="exp-new-dataset" value={selectedDataset}
          onChange={(event) => setDataset(event.target.value)}>
          {!names.length && <option value="">평가셋 없음</option>}
          {names.map((name) => <option key={name} value={name}>{name}</option>)}
        </select></label>
          : <label className="field"><span>질문 <span className="faint">· 한 줄에 한 질문</span></span>
            <textarea id="exp-new-questions" rows={3} value={questions} onChange={(event) => setQuestions(event.target.value)}
              placeholder="TS-05 오류가 뜨면 무엇을 확인하나요?" /></label>}
      </fieldset>

      <fieldset className="form-stack">
        <legend className="sub-label">2. 기준 A</legend>
        <div className="actions">
          <Choice name="exp-new-start" value="default" current={start} onChange={setStart}>팀 기본 설정에서 시작</Choice>
          <Choice name="exp-new-start" value="experiment" current={start} onChange={setStart}>기존 실험에서 시작</Choice>
        </div>
        {start === "experiment" ? <>
          <ExperimentSelect id="exp-new-base" label="기준 실험" value={baseId} className="field" emptyLabel="실험을 고르세요"
            onChange={chooseBase} list={list} dataset={plan.dataset} />
          <p className="field-note">그 실험의 설정과 데이터(인덱스)를 그대로 씁니다. 같은 평가셋으로 끝난 실험이면 A를 다시 실행하지 않습니다.</p>
        </> : <>
          <div className="actions" role="group" aria-label="A의 데이터">
            <Choice name="exp-new-data" value="build" current={dataKind} onChange={setDataKind}>데이터를 설정대로 새로 만들기</Choice>
            <Choice name="exp-new-data" value="existing" current={dataKind} onChange={setDataKind}>기존 데이터 사용</Choice>
          </div>
          {dataKind === "existing" && <DataPicker name="exp-new-a-data" label="A 데이터" value={data} onChange={setData} />}
          <details className="details-block">
            <summary>A 세부 설정 (선택 · 저장한 단계 설정으로 바꾸기)</summary>
            <div className="field-grid">{stageList.filter((key) => !(dataKind === "existing" && OFFLINE.has(key))).map((key) =>
              <AStagePicker key={key} stage={key} value={aStages[key]}
                onChange={(choice) => setAStages((prior) => ({ ...prior, [key]: choice }))} />)}</div>
          </details>
        </>}
      </fieldset>

      <fieldset className="form-stack">
        <legend className="sub-label">3. 비교</legend>
        <div className="actions">
          <Choice name="exp-new-compare" value={true} current={compare} onChange={setCompare}>B와 비교 (한 가지만 바꾸기)</Choice>
          <Choice name="exp-new-compare" value={false} current={compare} onChange={setCompare}>A만 실행{start === "experiment" ? " (같은 설정으로 재현)" : ""}</Choice>
        </div>
        {compare && <>
          <label className="field">B에서 바꿀 한 가지<select id="exp-new-stage" value={stage}
            onChange={(event) => { setStage(event.target.value); setValue(undefined); setBData(null); }}>
            <option value="">고르세요</option>
            <option value={DATA}>{CHANGE_LABELS[DATA]}</option>
            {stageList.map((key) => <option key={key} value={key}>{STAGE_SETTING_LABELS[key]}</option>)}
          </select></label>
          {stage === DATA && <DataPicker name="exp-new-b-data" label="B 데이터" value={bData} onChange={setBData} />}
          {stage && stage !== DATA && <>
            <SettingPicker id="exp-new-value" label={`B ${STAGE_SETTING_LABELS[stage]} 값`}
              choices={[{ value: "", name: "고르세요" }, ...bChoices.choices]} value={value ?? ""} onChange={setValue} />
            {OFFLINE.has(stage) && <p className="field-note">파싱·청킹·임베딩을 바꾸면 B의 데이터는 바꾼 설정으로 새로 만듭니다.
              이미 만든 데이터끼리 비교하려면 '데이터'를 고르세요.</p>}
            <Status error={bChoices.error} loading={bChoices.loading}>{bChoices.loading && "고를 수 있는 값을 불러오는 중입니다."}</Status>
          </>}
        </>}
      </fieldset>

      {missing.length ? <p className="field-note">{missing[0]}</p>
        : <PlanPreview preview={stale ? null : preview.data} loading={stale || preview.loading} error={preview.error} />}

      <fieldset className="form-stack">
        <legend className="sub-label">4. 실행 전 기록</legend>
        <label className="field">목적<input id="exp-new-purpose" name="purpose" defaultValue={base?.purpose || ""} /></label>
        <label className="field">가설<input id="exp-new-hypothesis" name="hypothesis" defaultValue={base?.hypothesis || ""} /></label>
        <label className="field">예상 결과<textarea id="exp-new-expected" key={`expected-${preLoading}`} name="expected_result"
          className="note-text" rows={2} maxLength={20000} defaultValue={pre.expected_result || ""} readOnly={preLoading}
          placeholder={preLoading ? "기준 실험의 기록을 불러오는 중" : undefined} /></label>
        <label className="field">반증 기준 (이 결과면 가설이 틀렸다고 본다)<textarea id="exp-new-falsification"
          key={`falsification-${preLoading}`} name="falsification_criteria" className="note-text" rows={2} maxLength={20000}
          defaultValue={pre.falsification_criteria || ""} readOnly={preLoading}
          placeholder={preLoading ? "기준 실험의 기록을 불러오는 중" : undefined} /></label>
        <p className="field-note">가설·예상 결과·반증 기준은 {plan.change ? "B 실험의 " : ""}실행 전 기록으로 남고, 실행 뒤에는 바꿀 수 없습니다.</p>
      </fieldset>

      <div className="inline-form">
        <label className="narrow">반복<input id="exp-new-repeats" type="number" min={1} max={20} value={repeats}
          onChange={(event) => setRepeats(event.target.value)} /></label>
        <label className="checkbox-label"><input id="exp-new-generate" type="checkbox" checked={generate}
          onChange={(event) => setGenerate(event.target.checked)} /> 답변 생성</label>
      </div>
      <Status id="exp-new-status" error={state.error || datasetError} />
    </div>
  </Modal>;
}
