import { Button } from '../../components/ui.jsx';

export const isExperimentSubmit = event => event.nativeEvent?.submitter?.id === 'exp-new-submit';

/** Next and Run must not share a DOM button: click default actions run after React updates it. */
export function WizardActions({ step, setStep, close, canAdvance, ready, preLoading, busy, compare }) {
  return <>
    <Button key="cancel" className="btn btn-quiet" onClick={close}>취소</Button>
    {step > 1 && <Button key="back" onClick={event => { event.preventDefault(); setStep(step-1); }}>이전</Button>}
    {step < 3
      ? <Button key="next" id="exp-wizard-next" type="button" className="btn btn-primary" disabled={!canAdvance}
          onClick={event => { event.preventDefault(); setStep(step+1); }}>다음</Button>
      : <Button key="run" id="exp-new-submit" type="submit" form="exp-new-form" className="btn btn-primary"
          busy={busy} disabled={!ready || preLoading}>{compare ? 'A/B 실행' : '실행'}</Button>}
  </>;
}
