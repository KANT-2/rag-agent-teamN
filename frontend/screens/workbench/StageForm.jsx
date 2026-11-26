import { Field, FieldSet, Radio, RadioGroup, TextArea } from '../../components/form.jsx';
import { useEffect, useState } from 'react';
import { api } from '../../lib/api.js';
import { useAction } from '../../lib/hooks.js';
import { InvalidFieldsContext, useInvalidFields } from '../../lib/validity.js';
import { WorkParamLayout } from '../../components/pipeline/ParamForm.jsx';
import { Status } from '../../components/ui.jsx';
import { StageEditor } from './StageEditor.jsx';
import { DataResultPicker, sourceRefs, sourceSelection } from './DataResultPicker.jsx';
import { RUN_STAGES, workHref, workPath } from './work-api.js';

export function StageForm({ work, stage, catalog, operatorCatalog, detail, blocked, run, goNext,
  question, onQuestionChange, testQuestion, error, setError, onDraft, onPreview }) {
  const [invalidField, reportInvalid] = useInvalidFields();
  const [draft, setDraft] = useState(detail.config);
  const [useData, setUseData] = useState(false);
  const [selectedSources, setSelectedSources] = useState([]);
  const identity = `${work.work_id}:${stage.key}:${detail.revision}`;
  const hasData = ['parse', 'chunking', 'embed'].includes(stage.key);
  const generation = stage.key === 'generation';
  const validation = stage.key === 'validation';
  const canRun = RUN_STAGES.has(stage.key);
  const ready = work.ready.includes(stage.key);
  const hasIndex = work.completed.includes('embed');
  const testReady = hasIndex && Boolean(testQuestion.trim());
  const changed = JSON.stringify(draft) !== JSON.stringify(detail.config);
  const [test, testing] = useAction(async (config, input) => {
    const result = await api(`${workPath(work.work_id, stage.key)}/preview`, {
      method: 'POST', body: { config, revision: detail.revision, question: input },
      sendKey: input !== null && !['query', 'bm25'].includes(stage.key),
    });
    return { result, config, input };
  });
  const tested = !testing.busy && !testing.error && testing.result?.config === draft
    && (testing.result.input === null || testing.result.input === testQuestion.trim()) ? testing.result.result : null;
  useEffect(() => { onDraft({ identity, config: draft, changed }); }, [identity, draft, changed, onDraft]);
  useEffect(() => {
    onPreview({ identity, result: tested, busy: testing.busy, error: testing.error });
  }, [identity, tested, testing.busy, testing.error, onPreview]);
  function readConfig() {
    if (invalidField) {
      setError('입력한 설정 값을 확인하세요.');
      invalidField();
      return null;
    }
    return draft;
  }
  return <form id="work-stage-form" className="form-stack" onSubmit={event => {
    event.preventDefault();
    if (useData) {
      if (!blocked && sourceSelection(work, selectedSources)) run(detail.config, detail.revision, undefined, sourceRefs(selectedSources, stage.key));
      return;
    }
    const action = event.nativeEvent.submitter?.value;
    const checkAnswer = !canRun && validation && action === 'answer';
    if (!canRun && !['test', 'answer'].includes(action)) return;
    if (blocked || testing.busy || (canRun ? !ready : checkAnswer ? !work.completed.includes('generation') : !testReady)) return;
    if (generation && !question.trim()) {
      setError('질문을 입력하세요.');
      event.currentTarget.elements.question.focus();
      return;
    }
    const config = readConfig();
    if (!config) return;
    if (canRun) run(config, detail.revision, generation ? question.trim() : undefined);
    else test(config, checkAnswer ? null : testQuestion.trim());
  }}>
    {hasData && <FieldSet disabled={blocked} legend="입력" variant="plain">
      <RadioGroup>
        <Radio name="work-input-mode" checked={!useData} onChange={() => setUseData(false)}>새로 실행</Radio>
        <Radio name="work-input-mode" checked={useData} onChange={() => setUseData(true)}>저장된 결과 사용</Radio>
      </RadioGroup>
    </FieldSet>}
    {useData ? <>
      <DataResultPicker work={work} stage={stage.key} selected={selectedSources} onChange={setSelectedSources} blocked={blocked} />
      <div className="work-execute"><button id="work-use-data" className="btn btn-primary" type="submit"
        disabled={blocked || !sourceSelection(work, selectedSources)}>선택한 결과 사용</button></div>
    </> : <>
      {generation && <Field label="질문">
        <TextArea name="question" rows={3} maxLength={2000} value={question} disabled={blocked || testing.busy}
          onChange={event => onQuestionChange(event.target.value)} required />
      </Field>}
      <fieldset id={generation ? 'work-generation-settings' : undefined} className="work-settings-fields" disabled={blocked || testing.busy}>
        <legend className="sr-only">{generation ? '답변 설정' : '단계 설정'}</legend>
        <div id="work-editor"><InvalidFieldsContext.Provider value={reportInvalid}><WorkParamLayout.Provider value>
          <StageEditor stage={stage} workflow={catalog} catalog={operatorCatalog}
            value={draft} onChange={setDraft} onError={setError} />
        </WorkParamLayout.Provider></InvalidFieldsContext.Provider></div>
      </fieldset>
      <div className="work-execute" hidden={!canRun && !changed}>
        {changed && <p className="work-config-state changed" role="status">
          {canRun ? '설정 변경됨. 실행하면 반영됩니다.' : '설정 변경됨. 적용하면 다음 답변부터 사용합니다.'}
        </p>}
        {generation && !hasIndex && <p className="note">검색용 변환과 색인을 먼저 완료하세요. <a href={workHref(work.work_id, 'embed')}>해당 단계로 이동</a></p>}
        {canRun && !ready && hasData && <p className="note">앞 단계를 먼저 완료하세요. <a href={workHref(work.work_id, stage.after?.[0] || 'parse')}>해당 단계로 이동</a></p>}
        <div className="actions">
          {canRun ? <button id="work-run" className="btn btn-primary" type="submit" disabled={blocked || !ready}>
            {generation ? '답 쓰기' : '이 설정으로 실행'}
          </button> : changed && <>
            <button id="work-apply" className="btn btn-primary" type="button" disabled={blocked || testing.busy} onClick={() => {
              const config = readConfig();
              if (config) goNext(config, detail.revision);
            }}>설정 적용</button>
          </>}
        </div>
      </div>
    </>}
    <Status id="work-stage-status" error={error} />
  </form>;
}
