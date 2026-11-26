import { FriendlyError } from "../../components/FriendlyError.jsx";
import { useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';
import { plain } from '../../lib/glossary.js';
import { navigate } from '../../lib/router.js';
import { Field, TextInput } from '../../components/form.jsx';
import { Button } from '../../components/ui.jsx';
import { workHref, workPath } from './work-api.js';
import { runDefaults } from './default-run.js';
export function DefaultRun({ work, catalog, onWork, blocked, onRunning }) {
  const [question,setQuestion] = useState(work.question || '용지가 걸리면 어떻게 하나요?');
  const [state,setState] = useState({ busy:false, stage:null, error:null, done:false });
  const controller = useRef(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function start() {
    if (controller.current) return;
    const abort = new AbortController(); controller.current = abort;
    setState({busy:true,stage:null,error:null,done:false}); onRunning(true);
    try {
      await runDefaults({workId:work.work_id, workflow:catalog.workflow, question:question.trim(), signal:abort.signal,
        onWork, onStage:stage => { setState(prior => ({...prior,stage})); navigate(workHref(work.work_id,stage)); }});
      setState(prior => ({...prior,busy:false,done:true}));
      navigate(workHref(work.work_id,'generation'));
    } catch (error) {
      if (!abort.signal.aborted) setState(prior => ({...prior,busy:false,error}));
    } finally { onRunning(false); controller.current = null; }
  }
  async function stop() {
    controller.current?.abort();
    try {
      const current = await api(workPath(work.work_id));
      if (['queued','running'].includes(current.job?.status)) await api(`${workPath(work.work_id)}/jobs/${encodeURIComponent(current.job.job_id)}/cancel`,{method:'POST'});
      setState(prior => ({...prior,busy:false,error:new Error('실행을 멈췄어요. 현재 역에서 결과를 확인해 주세요.')}));
    } catch (error) { setState(prior => ({...prior,busy:false,error})); }
  }
  return <section className="block default-run" aria-label="기본 설정으로 실행">
    <Field label="끝까지 실행한 뒤 물어볼 질문"><TextInput value={question} maxLength={2000} onChange={e => setQuestion(e.target.value)} disabled={state.busy} /></Field>
    <p className="note">남은 역을 기본값으로 이어서 실행해요. 팀 기본 설정을 써요. 변환·답 모델에 따라 내 API 키와 비용이 필요할 수 있어요.</p>
    {!question.trim() && <p className="note">끝까지 실행한 뒤 물어볼 질문을 먼저 적어 주세요.</p>}
    <div className="actions"><Button id="work-run-defaults" className="btn btn-primary" disabled={blocked || !question.trim()} busy={state.busy} onClick={start}>기본 설정으로 끝까지 실행</Button>
      {state.busy && <Button onClick={stop}>실행 멈추기</Button>}</div>
    <div className="default-run-progress" role="status" aria-live="polite">{state.busy && `${plain(state.stage || 'parse')}역을 지나고 있어요.`}
      {state.done && '모든 역을 지나 답이 도착했어요. 아래에서 답과 근거를 확인해 보세요.'}
      {state.error && <><p>{plain(state.error.stage || state.stage)}역에서 멈췄어요.</p><FriendlyError error={state.error} /><a className="btn" href={workHref(work.work_id,state.error.stage || state.stage)}>멈춘 단계 확인하기</a><Button onClick={start}>남은 단계 다시 실행</Button></>}
    </div>
  </section>;
}
