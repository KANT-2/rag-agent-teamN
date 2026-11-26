import { FriendlyError } from "../../components/FriendlyError.jsx";
import { Modal } from "../../components/Modal.jsx";
import { useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';
import { plain } from '../../lib/glossary.js';
import { navigate } from '../../lib/router.js';
import { Field, TextInput } from '../../components/form.jsx';
import { Button } from '../../components/ui.jsx';
import { workHref, workPath } from './work-api.js';
import { runDefaults } from './default-run.js';

/** 남은 역을 팀 기본 설정으로 끝까지 실행하는 상태. 버튼(머리글)과 진행 줄(머리글 아래)이 함께 쓴다. */
export function useDefaultRun({ work, catalog, onWork, onRunning }) {
  const [question, setQuestion] = useState(work?.question || '용지가 걸리면 어떻게 하나요?');
  const [state, setState] = useState({ busy: false, stage: null, error: null, done: false });
  const [open, setOpen] = useState(false);
  const controller = useRef(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function start() {
    if (controller.current || !work) return;
    setOpen(false);
    const abort = new AbortController(); controller.current = abort;
    setState({ busy: true, stage: null, error: null, done: false }); onRunning(true);
    try {
      await runDefaults({ workId: work.work_id, workflow: catalog.workflow, question: question.trim(), signal: abort.signal,
        onWork, onStage: stage => { setState(prior => ({ ...prior, stage })); navigate(workHref(work.work_id, stage)); } });
      setState(prior => ({ ...prior, busy: false, done: true }));
      navigate(workHref(work.work_id, 'generation'));
    } catch (error) {
      if (!abort.signal.aborted) setState(prior => ({ ...prior, busy: false, error }));
    } finally { onRunning(false); controller.current = null; }
  }
  async function stop() {
    controller.current?.abort();
    try {
      const current = await api(workPath(work.work_id));
      if (['queued', 'running'].includes(current.job?.status)) await api(`${workPath(work.work_id)}/jobs/${encodeURIComponent(current.job.job_id)}/cancel`, { method: 'POST' });
      setState(prior => ({ ...prior, busy: false, error: new Error('실행을 멈췄어요. 현재 역에서 결과를 확인해 주세요.') }));
    } catch (error) { setState(prior => ({ ...prior, busy: false, error })); }
  }
  return { question, setQuestion, state, open, setOpen, start, stop };
}

/** 머리글의 주 버튼 + 질문을 받는 작은 대화상자 */
export function DefaultRunButton({ run, blocked }) {
  const { question, setQuestion, state, open, setOpen, start } = run;
  return <>
    <Button id="work-run-defaults" className="btn btn-primary" disabled={blocked} busy={state.busy} onClick={() => setOpen(true)}>기본 설정으로 끝까지 실행</Button>
    {open && <Modal open id="work-run-dialog" size="sm" title="기본 설정으로 끝까지 실행" onClose={() => setOpen(false)} initialFocus="input"
      footer={<><Button className="btn btn-quiet" onClick={() => setOpen(false)}>취소</Button>
        <Button id="work-run-start" className="btn btn-primary" disabled={!question.trim()} onClick={start}>실행</Button></>}>
      <div className="form-stack">
        <Field label="끝까지 간 뒤 물어볼 질문"><TextInput value={question} maxLength={2000} onChange={e => setQuestion(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && question.trim()) start(); }} /></Field>
        <p className="note">남은 역을 팀 기본 설정으로 이어서 실행해요. 변환, 답 모델에 따라 내 API 키와 비용이 필요할 수 있어요.</p>
      </div>
    </Modal>}
  </>;
}

/** 머리글 아래 진행 줄. 실행하지 않았으면 아무것도 그리지 않는다. */
export function DefaultRunProgress({ run, work }) {
  const { state, stop, start } = run;
  if (!state.busy && !state.done && !state.error) return null;
  return <div className="default-run-progress" role="status" aria-live="polite">
    {state.busy && <><span>{plain(state.stage || 'parse')}역을 지나고 있어요.</span><Button className="btn btn-sm" onClick={stop}>실행 멈추기</Button></>}
    {state.done && <span>모든 역을 지나 답이 도착했어요. 아래에서 답과 근거를 확인해 보세요.</span>}
    {state.error && <><span>{plain(state.error.stage || state.stage)}역에서 멈췄어요.</span><FriendlyError error={state.error} />
      <a className="btn btn-sm" href={workHref(work.work_id, state.error.stage || state.stage)}>멈춘 단계 확인하기</a>
      <Button className="btn btn-sm" onClick={start}>남은 역 다시 실행</Button></>}
  </div>;
}
