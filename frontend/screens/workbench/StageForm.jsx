import { OptionExamples } from "../../components/OptionExamples.jsx";
import { Field, FieldSet, Radio, RadioGroup, TextArea } from "../../components/form.jsx";
import { useEffect, useState } from "react";
import { api } from "../../lib/api.js";
import { useAction, useAsync } from "../../lib/hooks.js";
import { stageSettingSummary } from "../../lib/stage-settings.js";
import { InvalidFieldsContext, useInvalidFields } from "../../lib/validity.js";
import { RawData } from "../../components/previews.jsx";
import { SettingPicker, useSaveStageSetting } from "../../components/StageSettings.jsx";
import { LoadState, Status } from "../../components/ui.jsx";
import { StageEditor } from "./StageEditor.jsx";
import { WorkResultPanel } from "./WorkResults.jsx";
import { DataResultPicker, sourceRefs, sourceSelection } from "./DataResultPicker.jsx";
import { RUN_STAGES, workHref, workPath } from "./work-api.js";

/** 설정 단계에서 최근 답변 실행의 이 단계 결과 (펼칠 때 받는다) */
export function LastAnswerResult({ work, stage, source }) {
  const [open, setOpen] = useState(() => work.completed.includes(stage));
  useEffect(() => { if (work.completed.includes(stage)) setOpen(true); }, [work.revision, stage]);
  const state = useAsync((signal) => api(`${workPath(work.work_id, stage)}/last-answer`, { signal }),
    [work.work_id, stage, work.revision], { enabled: open });
  return <details className="details-block" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>최근 답변 실행 결과</summary>
    {open && <>
      <LoadState loading={state.loading} error={state.error} retry={state.reload}>실행 결과를 불러오는 중이에요.</LoadState>
      {state.data && (state.data.result
        ? <WorkResultPanel stage={stage} result={state.data.result} offset={0} source={source} />
        : <p className="empty">최근 답변에서 이 단계의 실행 결과가 없어요.</p>)}
    </>}
  </details>;
}

/** 단계 설정 편집기와 실행·테스트·저장 버튼 */
export function StageForm({ work, stage, catalog, operatorCatalog, detail, settings, blocked, run, goNext,
  question, onQuestionChange, testQuestion, onTestQuestionChange, source, error, setError }) {
  const save = useSaveStageSetting();
  const [invalidField, reportInvalid] = useInvalidFields();
  const [draft, setDraft] = useState(detail.config);
  const [preferred, setPreferred] = useState("");
  const [version, setVersion] = useState(0);
  const [useData, setUseData] = useState(false);
  const [selectedSources, setSelectedSources] = useState([]);
  const hasData = ["parse", "chunking", "embed"].includes(stage.key);
  const generation = stage.key === "generation";
  const query = stage.key === "query";
  const validation = stage.key === "validation";
  const canRun = RUN_STAGES.has(stage.key);
  const ready = work.ready.includes(stage.key);
  const hasIndex = work.completed.includes("embed");
  const testReady = hasIndex && Boolean(testQuestion.trim());
  const [test, testing] = useAction(async (config, input) => {
    const result = await api(`${workPath(work.work_id, stage.key)}/preview`, {
      method: "POST", body: { config, revision: detail.revision, question: input },
      sendKey: input !== null && !["query", "bm25"].includes(stage.key),
    });
    return { result, config, input };
  });
  const tested = !testing.busy && !testing.error && testing.result?.config === draft
    && (testing.result.input === null || testing.result.input === testQuestion.trim()) ? testing.result.result : null;
  const options = settings.filter((item) => item.stage === stage.key);
  const choices = [{ value: "", name: "이 작업의 설정" }, ...options.map((item) => ({
    value: item.setting_id, name: item.name, summary: stageSettingSummary(stage.key, item.config, operatorCatalog),
  }))];
  const load = (saved) => {
    setPreferred(saved?.setting_id || "");
    setDraft(saved?.config || detail.config);
    setVersion((value) => value + 1);
  };

  /** 잘못된 칸이 있으면 알리고 그 칸을 보여 준 뒤 null */
  function readConfig() {
    if (invalidField) {
      setError("입력한 설정 값을 확인하세요.");
      invalidField();
      return null;
    }
    return draft;
  }
  return (
    <form id="work-stage-form" className="form-stack" onSubmit={(event) => {
      event.preventDefault();
      if (useData) {
        if (!blocked && sourceSelection(work, selectedSources)) {
          run(detail.config, detail.revision, undefined, sourceRefs(selectedSources, stage.key));
        }
        return;
      }
      if (blocked || testing.busy || (canRun ? !ready : !testReady)) return;
      if (generation && !question.trim()) {
        setError("질문을 입력하세요.");
        event.currentTarget.elements.question.focus();
        return;
      }
      const config = readConfig();
      if (!config) return;
      if (canRun) run(config, detail.revision, generation ? question.trim() : undefined);
      else test(config, testQuestion.trim());
    }}>
      {hasData && <FieldSet disabled={blocked} legend="실행 방식" variant="plain">
        <RadioGroup>
        <Radio name="work-input-mode" checked={!useData} onChange={() => setUseData(false)}>새로 실행</Radio>
        <Radio name="work-input-mode" checked={useData} onChange={() => setUseData(true)}>데이터 탭 결과 사용</Radio>
        </RadioGroup>
      </FieldSet>}
      {useData ? <>
        <DataResultPicker work={work} stage={stage.key} selected={selectedSources} onChange={setSelectedSources} blocked={blocked} />
        <button id="work-use-data" className="btn btn-primary" type="submit"
          disabled={blocked || !sourceSelection(work, selectedSources)}>선택한 결과 사용</button>
      </> : <>
      {generation && <Field label="질문"><TextArea name="question" rows={3} maxLength={2000} value={question} disabled={blocked}
          onChange={(event) => onQuestionChange(event.target.value)} required />
      </Field>}
      {!canRun && !query && <Field label="테스트 질문"><TextArea name="test-question" rows={3} maxLength={2000} value={testQuestion} disabled={blocked || testing.busy}
          onChange={(event) => onTestQuestionChange(event.target.value)} />
      </Field>}
      {query && (testQuestion.trim() ? <p className="note">테스트 질문 · {testQuestion}</p>
        : <p className="note"><a href={workHref(work.work_id, "query_embedding")}>질문 임베딩</a>에서 테스트 질문을 입력할 수 있어요.</p>)}
      {(generation || !canRun) && !hasIndex && <p className="note">검색용 변환·색인을 먼저 끝내야 해요. <a href={workHref(work.work_id,"embed")}>그 단계로 가기</a></p>}
      {canRun && !ready && <p className="note">앞 단계가 끝나야 실행할 수 있어요. <a href={workHref(work.work_id, stage.after?.[0] || 'embed')}>먼저 할 단계로 가기</a></p>}
      {!canRun && hasIndex && !testQuestion.trim() && <p className="note">테스트 질문을 입력하면 실행할 수 있어요.{query && <a href={workHref(work.work_id,'query_embedding')}>질문 입력하러 가기</a>}</p>}
      {validation && !work.completed.includes("generation") && <p className="note">답 쓰기를 먼저 끝내야 답에 붙은 근거를 확인할 수 있어요. <a href={workHref(work.work_id,"generation")}>답 쓰기로 가기</a></p>}
      {blocked && <p className="note">현재 실행이 끝나면 버튼을 누를 수 있어요. 위 실행 상태를 확인해 주세요.</p>}
      <div className="actions">
        {canRun && <button id="work-run" className="btn btn-primary" type="submit" disabled={blocked || !ready}>
          {generation ? "답 쓰기" : detail.result && !detail.matches_baseline ? "이 단계 다시 실행" : "이 단계 실행"}
        </button>}
        {!canRun && <>
          <button className="btn" type="submit" disabled={blocked || testing.busy || !testReady}>테스트 실행</button>
          {validation && <button className="btn" type="button" disabled={blocked || testing.busy || !work.completed.includes("generation")} onClick={() => {
            const config = readConfig();
            if (config) test(config, null);
          }}>근거 확인 실행</button>}
          <button id="work-next" className="btn btn-primary" type="button" disabled={blocked || testing.busy} onClick={() => {
            const config = readConfig();
            if (config) goNext(config, detail.revision);
          }}>다음</button>
        </>}
        <details className="details-block"><summary>더 보기</summary><p className="note">이 단계의 설정을 저장해 다른 작업에서 다시 써요.</p><button id="work-save" className="btn" type="button" disabled={blocked || testing.busy} onClick={() => {
          const config = readConfig();
          if (config) save({ stage: stage.key, config, onSaved: load });
        }}>설정 저장하기</button></details>
      </div>
      <div id="work-presets">{options.length > 0 && <SettingPicker id="work-preset" label="저장한 설정" choices={choices}
        value={preferred} onChange={(id) => load(options.find((setting) => setting.setting_id === id))} />}</div>
      <div className="options-with-example"><div id="work-editor">
        <InvalidFieldsContext.Provider value={reportInvalid}>
          <StageEditor key={version} stage={stage} workflow={catalog}
            catalog={operatorCatalog} value={draft} onChange={setDraft} onError={setError} />
        </InvalidFieldsContext.Provider>
      </div>
      <OptionExamples stage={stage.key} current={detail.config} changed={draft} workId={work.work_id} question={generation ? question : testQuestion} />
      </div>
      {!canRun && <RawData summary="입력값 미리보기" data={draft} open={Boolean(tested || work.completed.includes(stage.key))} />}
      {testing.busy && <LoadState loading className="work-result-loading">테스트를 실행하는 중이에요.</LoadState>}
      {testing.error && <Status error={testing.error} />}
      {tested && <>
        <WorkResultPanel stage={stage.key} result={tested} label="테스트 결과" offset={0} source={source} />
        {tested.total > tested.rows.length && <p className="small faint">전체 {tested.total}개 중 처음 {tested.rows.length}개를 보여 줘요.</p>}
      </>}
      </>}
      <Status id="work-stage-status" error={error} />
    </form>
  );
}
