import { useState } from "react";
import { Modal } from "../../components/Modal.jsx";
import { SearchFields, quickSearch } from "../../components/SearchSettings.jsx";
import { SettingPicker } from "../../components/StageSettings.jsx";
import { PipelineEditor } from "../../components/pipeline/PipelineEditor.jsx";
import { Button, Status } from "../../components/ui.jsx";
import { api, useSession } from "../../lib/api.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { watchJob } from "../../lib/jobs.js";
import { STAGE_SETTING_LABELS } from "../../lib/labels.js";
import { datasets, operators, stageSettings } from "../../lib/resources.js";
import { STAGE_SETTING_ROUTES, stageSettingSummary } from "../../lib/stage-settings.js";
import { ExperimentSelect } from "./ExperimentSelect.jsx";

const VERSION_PAGE = 100;
const VERSION_PARALLEL = 4;

/**
 * 저장된 데이터 버전 전체: 첫 쪽에서 총 개수를 보고 나머지 쪽은 몇 개씩 묶어 함께 받는다
 * (차례로 받으면 대화상자가 늦게 열리고, 한꺼번에 다 보내면 서버에 요청이 몰린다).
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

export function ComparisonDialog({ close, created }) {
  const { data: catalog } = operators.use();
  const settings = stageSettings.use();
  const versions = useAsync(async (signal) => Object.fromEntries(await Promise.all(
    [["parse", "pdf"], ["chunking", "chunking"], ["embed", "embedding"], ["retrieval", "search"]].map(async ([stage, path]) => {
      const rows = await allVersions(path, signal);
      return [stage, rows.filter((row) => stage === "retrieval" ? ["bm25", "dense", "hybrid"].includes(row.method)
        : Boolean(row[{ parse: "parse", chunking: "chunking", embed: "embed" }[stage]]))];
    }))), [], { keep: false });
  const versionKey = (row) => `version:${JSON.stringify([row.kind, row.record_id, row.filename])}`;
  const [values, setValues] = useState({});
  const stages = Object.entries(STAGE_SETTING_LABELS).filter(([stage]) =>
    stage === "answer" || stage in STAGE_SETTING_ROUTES || settings.data?.some((item) => item.stage === stage));
  const [submit, state] = useAction(async (fields) => {
    const questions = fields.get("questions").split("\n").map((line) => line.trim()).filter(Boolean);
    if (!questions.length) throw new Error("비교할 질문을 입력하세요.");
    const selections = (arm) => Object.fromEntries(stages.flatMap(([stage]) => {
      const value = values[`${arm}-${stage}`] || (arm === "a" ? "default" : "same");
      const record = versions.data?.[stage]?.find((row) => versionKey(row) === value);
      return value === "same" ? [] : [[stage, record ? { kind: record.kind, record_id: record.record_id, filename: record.filename }
        : value === "default" ? null : value]];
    }));
    const result = await api("/experiments/comparison", { method: "POST", sendKey: true, body: {
      name: fields.get("name").trim(), questions, a: selections("a"), b: selections("b"),
    } });
    result.job_ids.forEach(watchJob);
    created(...result.experiments);
  });
  return <Modal id="exp-comparison-panel" open onClose={close} title="새 비교 실험" as="form"
    bodyProps={{ id: "exp-comparison-form", onSubmit: (e) => { e.preventDefault(); submit(new FormData(e.currentTarget)); } }}
    footer={<><Button className="btn btn-quiet" onClick={close}>취소</Button>
      <Button id="exp-comparison-submit" form="exp-comparison-form" type="submit" className="btn btn-primary"
        disabled={!settings.data || versions.loading || Boolean(versions.error)} busy={state.busy}>비교 실행</Button></>}>
    <div className="form-stack">
      <label className="field">실험 이름<input id="exp-comparison-name" name="name" placeholder="비우면 첫 질문을 이름으로 사용" /></label>
      <div id="exp-comparison-settings" className="form-stack">{stages.map(([stage, label]) => {
        const saved = settings.data?.filter((item) => item.stage === stage) || [];
        const choices = [{ value: "default", name: stage === "answer" ? "Mock 테스트 답변" : "팀 기본 설정" },
          ...(versions.data?.[stage] || []).map((item) => ({ value: versionKey(item), name: item.alias,
            summary: `${item.filename || item.question || ""} · ${item.version}` })),
          ...saved.map((item) => ({ value: item.setting_id, name: item.name, summary: stageSettingSummary(stage, item.config, catalog) }))];
        const picker = (arm) => {
          const field = `${arm}-${stage}`;
          return <SettingPicker id={`exp-compare-${field}`} label={`${arm === "a" ? "기준 A" : "비교 B"} ${label} 설정`}
            choices={arm === "a" ? choices : [{ value: "same", name: "A와 같음" }, ...choices]}
            value={values[field]} onChange={(value) => setValues((prior) => ({ ...prior, [field]: value }))} />;
        };
        return <section className="comparison-setting-stage" key={stage}>
          <div className="block-head"><h3 className="sub-label">{label}</h3>
            {!saved.length && STAGE_SETTING_ROUTES[stage] && <a className="small" href={STAGE_SETTING_ROUTES[stage]} onClick={close}>설정 만들기</a>}</div>
          <div className="field-grid">{picker("a")}{picker("b")}</div>
        </section>;
      })}</div>
      <label className="field"><span>비교할 질문 <span className="faint">· 한 줄에 한 질문</span></span>
        <textarea id="exp-comparison-questions" name="questions" rows={4} required placeholder="TS-05 오류가 뜨면 무엇을 확인하나요?" /></label>
      <Status id="exp-comparison-status" error={state.error || settings.error || versions.error} loading={settings.loading || versions.loading}>
        {(settings.loading || versions.loading) && "설정과 저장된 데이터 버전을 불러오는 중입니다."}</Status>
    </div>
  </Modal>;
}

export function DatasetDialog({ list, clone, close, created }) {
  const { data: names = [], error: datasetError } = datasets.use();
  const session = useSession();
  const [parent, setParent] = useState(clone?.experiment_id || "");
  const [dataset, setDataset] = useState(clone?.dataset_name || "");
  const selected = names.includes(dataset) ? dataset : names[0] || "";
  const cfg = useAsync((signal) => api(parent ? `/experiments/${encodeURIComponent(parent)}/config` : "/config/default", { signal }),
    [parent], { keep: false });
  // 복제할 때는 원래 실험의 실행 전 기록(예상 결과·반증 기준)도 가져와 채운다
  const cloneNote = useAsync((signal) => api(`/experiments/${encodeURIComponent(clone.experiment_id)}/note`, { signal }),
    [clone?.experiment_id], { enabled: Boolean(clone) });
  const pre = cloneNote.data?.note?.content || {};
  // 원래 기록을 받기 전에 쓴 내용이 받은 값으로 덮이지 않게, 받을 때까지는 읽기 전용으로 둔다
  const preLoading = Boolean(clone) && cloneNote.data === undefined && !cloneNote.error;
  const initial = cfg.data && quickSearch(cfg.data);
  const [draft, setDraft] = useState(null);
  const [pipelineDraft, setPipelineDraft] = useState(null);
  const config = pipelineDraft && pipelineDraft.source === cfg.data ? pipelineDraft.config : cfg.data;
  const quick = draft && draft.source === cfg.data ? draft.fields : initial;
  const [submit, state] = useAction(async (fields) => {
    const name = fields.get("name").trim();
    if (!name || !selected) throw new Error("실험 이름과 데이터셋을 입력하세요.");
    const changes = Object.fromEntries(Object.entries(quick).filter(([key, value]) =>
      value !== initial[key] && !(key === "method" && value === "custom")));
    const result = await api("/experiments", { method: "POST", body: {
      name, owner: fields.get("owner")?.trim() || "web", dataset: selected, config, quick: changes,
      purpose: fields.get("purpose").trim(), hypothesis: fields.get("hypothesis").trim(), parent_experiment_id: parent || null,
      expected_result: fields.get("expected_result").trim(), falsification_criteria: fields.get("falsification_criteria").trim(),
      repeats: Number(fields.get("repeats")) || 1, generate: fields.has("generate"), enqueue: true,
    } });
    if (result.job_id) watchJob(result.job_id);
    created(result.experiment_id);
  });
  return <Modal id="exp-dataset-panel" open onClose={close} title={clone ? `실험 복제 · ${clone.name}` : "새 데이터셋 실험"} as="form"
    initialFocus="#exp-ds-name" bodyProps={{ id: "exp-dataset-form", onSubmit: (e) => {
      e.preventDefault();
      if (cfg.data && !cfg.loading && !preLoading) submit(new FormData(e.currentTarget));
    } }} footer={<><Button className="btn btn-quiet" onClick={close}>취소</Button>
      <Button id="exp-ds-submit" type="submit" form="exp-dataset-form" className="btn btn-primary"
        busy={state.busy} disabled={!selected || !quick || cfg.loading || preLoading}
        data-tip={!selected ? "평가셋이 없어 실험을 만들 수 없습니다" : undefined}>대기열에 추가</Button></>}>
    <div className="form-stack">
      <div className="field-grid">
        <label className="field">실험 이름<input id="exp-ds-name" name="name" defaultValue={clone ? `${clone.name}-copy` : ""} required /></label>
        <label className="field">데이터셋<select id="exp-ds-dataset" value={selected} onChange={(e) => setDataset(e.target.value)}>
          {!names.length && <option value="">데이터셋 없음</option>}
          {names.map((name) => <option key={name} value={name}>{name}</option>)}
        </select></label>
        <ExperimentSelect id="exp-ds-parent" label="기준 실험" value={parent} className="field" emptyLabel="기본 설정 (baseline)"
          onChange={(value) => { setParent(value); setDraft(null); }} list={list} dataset={selected || null} />
        {!session.google_user && <label className="field">담당자<input id="exp-ds-owner" name="owner" defaultValue={clone?.owner || "web"} /></label>}
      </div>
      {config && <PipelineEditor value={config} onChange={(next) => setPipelineDraft({ source: cfg.data, config: next })}
        parts={["parse", "chunking", "indexes"]} open={["parse"]} scope="all" />}
      <label className="field">목적<input id="exp-ds-purpose" name="purpose" defaultValue={clone?.purpose || ""} /></label>
      <label className="field">가설<input id="exp-ds-hypothesis" name="hypothesis" defaultValue={clone?.hypothesis || ""} /></label>
      <label className="field">예상 결과<textarea id="exp-ds-expected" key={`expected-${preLoading}`} name="expected_result"
        className="note-text" rows={2} maxLength={20000} defaultValue={pre.expected_result || ""} readOnly={preLoading}
        placeholder={preLoading ? "원래 실험의 기록을 불러오는 중" : undefined} /></label>
      <label className="field">반증 기준 (이 결과면 가설이 틀렸다고 본다)<textarea id="exp-ds-falsification" key={`falsification-${preLoading}`}
        name="falsification_criteria" className="note-text" rows={2} maxLength={20000} defaultValue={pre.falsification_criteria || ""}
        readOnly={preLoading} placeholder={preLoading ? "원래 실험의 기록을 불러오는 중" : undefined} /></label>
      <p className="field-note">가설·예상 결과·반증 기준은 실행 전 기록으로 남고, 실행 뒤에는 바꿀 수 없습니다.</p>
      <div className="inline-form">
        {quick && <SearchFields prefix="exp-ds" value={quick} onChange={(fields) => setDraft({ source: cfg.data, fields })} />}
        <label className="narrow">반복<input id="exp-ds-repeats" name="repeats" type="number" min={1} max={20} defaultValue={clone?.notes?.repeats || 1} /></label>
        <label className="checkbox-label"><input id="exp-ds-generate" name="generate" type="checkbox" defaultChecked={Boolean(clone?.notes?.generate)} /> 답변 생성</label>
      </div>
      <Status id="exp-dataset-status" error={state.error || cfg.error || datasetError} loading={cfg.loading}>
        {cfg.loading && "실험 설정을 불러오는 중입니다."}
      </Status>
    </div>
  </Modal>;
}
